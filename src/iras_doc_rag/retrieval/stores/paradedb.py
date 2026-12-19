"""Chunk storage, dense search and BM25 search in ParadeDB (Postgres + pgvector + pg_search).

All pipeline configs share one table; the `index_name` column keeps their chunks apart
so ablation runs can live side by side.

Two searches over the same rows:
  dense_search  pgvector cosine distance on `embedding`. Exact scan (no ANN index): the
                corpus is a few hundred chunks per config, so a scan is fast and its
                results are deterministic, which keeps eval numbers stable.
  bm25_search   pg_search BM25 on `search_text` (English stemming, stopwords removed).

Both apply the same metadata filter (SearchFilter -> one SQL WHERE clause). The filter
columns are also in the BM25 index, so pg_search applies them inside the index scan.

`search_text` is what gets embedded (section path + LLM context + original text), so
keyword search sees the same words as dense search. `text` stays the original guide text.

Note: BM25 term statistics (how rare a word is) are computed over the whole table, i.e.
across all configs stored in it, not per config. Rankings within a config are barely
affected because every config holds the same guides.
"""

from collections.abc import Sequence

import numpy as np
import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql

from iras_doc_rag.models import Chunk, SearchFilter, SearchHit
from iras_doc_rag.settings import get_settings

# Columns shared by INSERT and SELECT, in Chunk field order.
CHUNK_COLUMNS = [
    "chunk_id",
    "source_id",
    "title",
    "edition",
    "published_date",
    "tax_type",
    "is_latest",
    "page_start",
    "page_end",
    "chunk_index",
    "text",
    "section_path",
    "context",
]


class ParadeDBStore:
    def __init__(self, table: str = "chunks", dimensions: int = 1536, dsn: str | None = None):
        self.table_name = table
        self.table = sql.Identifier(table)
        self.dimensions = dimensions
        self.dsn = dsn or get_settings().database_url

    def _connect(self) -> psycopg.Connection:
        conn = psycopg.connect(self.dsn)
        register_vector(conn)
        return conn

    def setup(self) -> None:
        """Create the extensions, the chunks table and its BM25 index if they don't exist.

        Tables created before Phase 3 get the two new columns (`id`, `search_text`) added;
        re-ingest a config to fill `search_text` for its rows.
        """
        names = {
            "table": self.table,
            "id_key": sql.Identifier(f"{self.table_name}_id_key"),
            "bm25": sql.Identifier(f"{self.table_name}_bm25"),
        }
        statements = [
            "CREATE EXTENSION IF NOT EXISTS vector",
            "CREATE EXTENSION IF NOT EXISTS pg_search",
            """
            CREATE TABLE IF NOT EXISTS {table} (
                index_name     text    NOT NULL,
                chunk_id       text    NOT NULL,
                source_id      text    NOT NULL,
                title          text    NOT NULL,
                edition        text,
                published_date date,
                tax_type       text    NOT NULL,
                is_latest      boolean NOT NULL,
                page_start     int     NOT NULL,
                page_end       int     NOT NULL,
                chunk_index    int     NOT NULL,
                text           text    NOT NULL,   -- original guide text, cited verbatim
                section_path   text[]  NOT NULL DEFAULT '{{}}',
                context        text,               -- LLM-written context (Phase 2)
                embedding      vector({dims}) NOT NULL,
                PRIMARY KEY (index_name, chunk_id)
            )
            """,
            # pg_search needs one unique integer key per row.
            "ALTER TABLE {table} ADD COLUMN IF NOT EXISTS id bigint GENERATED ALWAYS AS IDENTITY",
            "CREATE UNIQUE INDEX IF NOT EXISTS {id_key} ON {table} (id)",
            # Text for keyword search: section path + context + original text.
            "ALTER TABLE {table} ADD COLUMN IF NOT EXISTS search_text text NOT NULL DEFAULT ''",
            # BM25 index: the searched text plus every column a filter can use, so pg_search
            # applies filters inside the index scan. `pdb.literal` = match the whole value.
            """
            CREATE INDEX IF NOT EXISTS {bm25} ON {table} USING paradedb (
                id,
                (search_text::pdb.simple('stemmer=english', 'stopwords_language=english')),
                (index_name::pdb.literal),
                (source_id::pdb.literal),
                (tax_type::pdb.literal),
                is_latest,
                published_date
            )
            """,
        ]
        with psycopg.connect(self.dsn) as conn:
            for statement in statements:
                conn.execute(sql.SQL(statement).format(**names, dims=sql.Literal(self.dimensions)))

    def replace_index(
        self, index_name: str, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]
    ) -> None:
        """Replace every chunk stored under `index_name` in one transaction."""
        columns = sql.SQL(", ").join(
            map(sql.Identifier, ["index_name", *CHUNK_COLUMNS, "search_text"])
        )
        insert = sql.SQL(
            "INSERT INTO {table} ({columns}, embedding) VALUES ({values}) "
            "ON CONFLICT DO NOTHING"  # identical text on the same page -> keep one copy
        ).format(
            table=self.table,
            columns=columns,
            values=sql.SQL(", ").join(sql.Placeholder() * (len(CHUNK_COLUMNS) + 3)),
        )
        rows = [
            (
                index_name,
                *(getattr(c, col) for col in CHUNK_COLUMNS),
                c.embed_text,  # search_text
                np.asarray(v),
            )
            for c, v in zip(chunks, vectors, strict=True)
        ]
        with self._connect() as conn, conn.transaction():
            conn.execute(
                sql.SQL("DELETE FROM {table} WHERE index_name = %s").format(table=self.table),
                (index_name,),
            )
            with conn.cursor() as cur:
                cur.executemany(insert, rows)

    def dense_search(
        self, index_name: str, query_vector: Sequence[float], limit: int, filters: SearchFilter
    ) -> list[SearchHit]:
        """Nearest chunks by cosine similarity, after metadata filters."""
        where, params = filter_clause(index_name, filters)
        query = sql.SQL(
            "SELECT {columns}, 1 - (embedding <=> %s) AS score FROM {table} "
            "WHERE {where} ORDER BY embedding <=> %s LIMIT %s"
        ).format(columns=self._select_columns(), table=self.table, where=where)
        vec = np.asarray(query_vector)
        with self._connect() as conn:
            rows = conn.execute(query, [vec, *params, vec, limit]).fetchall()
        return [SearchHit(chunk=self._to_chunk(r[:-1]), score=float(r[-1])) for r in rows]

    def bm25_search(
        self, index_name: str, query: str, limit: int, filters: SearchFilter
    ) -> list[SearchHit]:
        """Best BM25 keyword matches, after metadata filters.

        `|||` matches chunks containing any of the query's words (after the same stemming
        and stopword removal as the index); BM25 ranks chunks with more, rarer matching
        words higher. The question is never parsed as query syntax, so any user text is safe.
        """
        where, params = filter_clause(index_name, filters)
        statement = sql.SQL(
            "SELECT {columns}, pdb.score(id) AS score FROM {table} "
            "WHERE search_text ||| %s AND {where} ORDER BY pdb.score(id) DESC LIMIT %s"
        ).format(columns=self._select_columns(), table=self.table, where=where)
        with self._connect() as conn:
            rows = conn.execute(statement, [query, *params, limit]).fetchall()
        return [SearchHit(chunk=self._to_chunk(r[:-1]), score=float(r[-1])) for r in rows]

    def get_chunk(self, index_name: str, source_id: str, chunk_index: int) -> Chunk | None:
        """One chunk by its position in a guide, or None if there is no such chunk."""
        query = sql.SQL(
            "SELECT {columns} FROM {table} "
            "WHERE index_name = %s AND source_id = %s AND chunk_index = %s LIMIT 1"
        ).format(columns=self._select_columns(), table=self.table)
        with self._connect() as conn:
            row = conn.execute(query, [index_name, source_id, chunk_index]).fetchone()
        return self._to_chunk(row) if row else None

    def all_chunks(self, index_name: str) -> list[Chunk]:
        """Every chunk of an index, in document order (used by the eval label mapping)."""
        query = sql.SQL(
            "SELECT {columns} FROM {table} WHERE index_name = %s ORDER BY source_id, chunk_index"
        ).format(columns=self._select_columns(), table=self.table)
        with self._connect() as conn:
            return [self._to_chunk(r) for r in conn.execute(query, (index_name,))]

    # --- helpers -------------------------------------------------------------

    @staticmethod
    def _select_columns() -> sql.Composable:
        return sql.SQL(", ").join(map(sql.Identifier, CHUNK_COLUMNS))

    @staticmethod
    def _to_chunk(row: Sequence) -> Chunk:
        values = dict(zip(CHUNK_COLUMNS, row, strict=True))
        if values["published_date"] is not None:
            values["published_date"] = values["published_date"].isoformat()
        values["section_path"] = list(values["section_path"] or [])
        return Chunk(**values)


def filter_clause(index_name: str, filters: SearchFilter) -> tuple[sql.Composed, list]:
    """The SQL WHERE clause (and its parameters) shared by dense and BM25 search."""
    clauses, params = [sql.SQL("index_name = %s")], [index_name]
    if filters.latest_only:
        clauses.append(sql.SQL("is_latest"))
    if filters.source_ids:
        clauses.append(sql.SQL("source_id = ANY(%s)"))
        params.append(list(filters.source_ids))
    if filters.tax_types:
        clauses.append(sql.SQL("tax_type = ANY(%s)"))
        params.append(list(filters.tax_types))
    if filters.published_from:
        clauses.append(sql.SQL("published_date >= %s"))
        params.append(filters.published_from)
    if filters.published_to:
        clauses.append(sql.SQL("published_date <= %s"))
        params.append(filters.published_to)
    return sql.SQL(" AND ").join(clauses), params
