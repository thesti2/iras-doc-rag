"""Chunk storage and dense search in ParadeDB (Postgres + pgvector + pg_search).

All pipeline configs share one table; the `index_name` column (the config's `name`)
keeps their chunks apart so ablation runs can live side by side.

Dense search is an exact cosine scan (no ANN index). The corpus is a few hundred
chunks, so an exact scan is fast and gives deterministic results, which keeps
eval numbers stable between runs. Phase 3 adds a pg_search BM25 index for hybrid search.
"""

from collections.abc import Sequence

import numpy as np
import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql

from iras_doc_rag.models import Chunk, SearchHit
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
        self.table = sql.Identifier(table)
        self.dimensions = dimensions
        self.dsn = dsn or get_settings().database_url

    def _connect(self) -> psycopg.Connection:
        conn = psycopg.connect(self.dsn)
        register_vector(conn)
        return conn

    def setup(self) -> None:
        """Create the pgvector extension and the chunks table if they don't exist."""
        with psycopg.connect(self.dsn) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.execute(
                sql.SQL(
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
                    """
                ).format(table=self.table, dims=sql.Literal(self.dimensions))
            )

    def replace_index(
        self, index_name: str, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]
    ) -> None:
        """Replace every chunk stored under `index_name` in one transaction."""
        columns = sql.SQL(", ").join(map(sql.Identifier, ["index_name", *CHUNK_COLUMNS]))
        insert = sql.SQL(
            "INSERT INTO {table} ({columns}, embedding) VALUES ({values}) "
            "ON CONFLICT DO NOTHING"  # identical text on the same page -> keep one copy
        ).format(
            table=self.table,
            columns=columns,
            values=sql.SQL(", ").join(sql.Placeholder() * (len(CHUNK_COLUMNS) + 2)),
        )
        rows = [
            (index_name, *(getattr(c, col) for col in CHUNK_COLUMNS), np.asarray(v))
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
        self,
        index_name: str,
        query_vector: Sequence[float],
        limit: int,
        latest_only: bool = True,
        source_ids: list[str] | None = None,
    ) -> list[SearchHit]:
        """Nearest chunks by cosine similarity, after metadata filters."""
        where, params = self._filters(index_name, latest_only, source_ids)
        query = sql.SQL(
            "SELECT {columns}, 1 - (embedding <=> %s) AS score FROM {table} "
            "WHERE {where} ORDER BY embedding <=> %s LIMIT %s"
        ).format(columns=self._select_columns(), table=self.table, where=where)
        vec = np.asarray(query_vector)
        with self._connect() as conn:
            rows = conn.execute(query, [vec, *params, vec, limit]).fetchall()
        return [SearchHit(chunk=self._to_chunk(r[:-1]), score=float(r[-1])) for r in rows]

    def all_chunks(self, index_name: str) -> list[Chunk]:
        """Every chunk of an index, in document order (used by the eval label mapping)."""
        query = sql.SQL(
            "SELECT {columns} FROM {table} WHERE index_name = %s ORDER BY source_id, chunk_index"
        ).format(columns=self._select_columns(), table=self.table)
        with self._connect() as conn:
            return [self._to_chunk(r) for r in conn.execute(query, (index_name,))]

    # --- helpers -------------------------------------------------------------

    @staticmethod
    def _filters(index_name: str, latest_only: bool, source_ids: list[str] | None):
        clauses = [sql.SQL("index_name = %s")]
        params: list = [index_name]
        if latest_only:
            clauses.append(sql.SQL("is_latest"))
        if source_ids:
            clauses.append(sql.SQL("source_id = ANY(%s)"))
            params.append(source_ids)
        return sql.SQL(" AND ").join(clauses), params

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
