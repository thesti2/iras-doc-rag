"""What we create inside the search service, as data in the format of Azure's REST API:

    data source -> indexer (with a skillset) -> index -> knowledge source -> knowledge base
    the guides     parse, chunk, embed          chunks   what to search      how to answer

Terraform creates the search service itself; it has no resources for these parts.
"""

from iras_doc_rag.answers import NOT_FOUND

INDEX = "iras-guides"
DATA_SOURCE = "iras-guides-files"
SKILLSET = "iras-guides-skills"
INDEXER = "iras-guides-indexer"
KNOWLEDGE_SOURCE = "iras-guides-source"
KNOWLEDGE_BASE = "iras-guides-kb"

EMBEDDING_MODEL = "text-embedding-3-small"  # the same as in our own pipeline
CHAT_MODEL = "gpt-5.6-luna"
DIMENSIONS = 1536

# Set on each PDF by azure/ingest.py and copied to every chunk, so searches can filter on it.
METADATA_FIELDS = ("guide_id", "title", "edition", "published_date", "tax_type", "is_latest")

# The same context and rules our own models get (agent/prompts.py). Without the first, Azure also
# searches for other countries' GST and adds remarks about them.
SEARCH_INSTRUCTIONS = """The sources are e-Tax Guides from IRAS, the tax authority of Singapore. \
Every question is about tax in Singapore, also when it doesn't say so."""
ANSWER_INSTRUCTIONS = f"""You answer questions about Singapore tax from IRAS e-Tax Guides.
- Use only facts stated in the retrieved sources, not general knowledge.
- Write in English, unless the question itself is written in another language.
- Quote figures, dates and conditions exactly as written.
- If the sources answer only some parts, answer those and say which part is not in the guides.
- If the sources answer no part of the question, reply with exactly: {NOT_FOUND}"""


def index(foundry_url: str, embedding_deployment: str) -> dict:
    """One entry per chunk."""

    def text(name: str, **options: bool) -> dict:
        return {"name": name, "type": "Edm.String", "searchable": False, **options}

    return {
        "name": INDEX,
        "fields": [
            {**text("chunk_id", searchable=True), "key": True, "analyzer": "keyword"},
            text("parent_id", filterable=True),  # the PDF a chunk came from, set by Azure
            text("chunk", searchable=True),
            {
                "name": "chunk_vector",
                "type": "Collection(Edm.Single)",
                "searchable": True,
                "retrievable": False,
                "stored": False,  # only needed for searching, so don't keep a second copy
                "dimensions": DIMENSIONS,
                "vectorSearchProfile": "vectors",
            },
            {"name": "page_start", "type": "Edm.Int32", "filterable": True},
            {"name": "page_end", "type": "Edm.Int32", "filterable": True},
            text("guide_id", filterable=True, facetable=True),
            text("title", searchable=True),
            text("edition"),
            text("published_date", filterable=True),
            text("tax_type", filterable=True),
            text("is_latest", filterable=True),
        ],
        "semantic": {  # what the semantic ranker reads
            "defaultConfiguration": "semantic",
            "configurations": [
                {
                    "name": "semantic",
                    "prioritizedFields": {
                        "titleField": {"fieldName": "title"},
                        "prioritizedContentFields": [{"fieldName": "chunk"}],
                    },
                }
            ],
        },
        "vectorSearch": {
            "algorithms": [{"name": "hnsw", "kind": "hnsw"}],
            "profiles": [{"name": "vectors", "algorithm": "hnsw", "vectorizer": "embed-question"}],
            "vectorizers": [
                {
                    "name": "embed-question",
                    "kind": "azureOpenAI",
                    "azureOpenAIParameters": {
                        "resourceUri": foundry_url,
                        "deploymentId": embedding_deployment,
                        "modelName": EMBEDDING_MODEL,
                    },
                }
            ],
        },
    }


def data_source(storage_account_id: str) -> dict:
    return {
        "name": DATA_SOURCE,
        "type": "azureblob",
        # An id instead of a key: the search service signs in with its own identity.
        "credentials": {"connectionString": f"ResourceId={storage_account_id};"},
        "container": {"name": "guides"},
    }


def skillset(foundry_url: str, embedding_deployment: str, chunk_tokens: int) -> dict:
    """What happens to each PDF: read and split it, embed each chunk, write each to the index."""
    chunks = "/document/text_sections/*"
    read_and_chunk = {
        "@odata.type": "#Microsoft.Skills.Util.ContentUnderstandingSkill",
        "name": "read-and-chunk",
        "context": "/document",
        "extractionOptions": ["locationMetadata"],  # page numbers, for our citations
        # "semantic" = split at headings and paragraphs, not after a fixed number of characters.
        "chunkingProperties": {
            "method": "semantic",
            "unit": "tokens",
            "maximumLength": chunk_tokens,
        },
        "inputs": [{"name": "file_data", "source": "/document/file_data"}],
        "outputs": [{"name": "text_sections", "targetName": "text_sections"}],
    }
    embed = {
        "@odata.type": "#Microsoft.Skills.Text.AzureOpenAIEmbeddingSkill",
        "name": "embed",
        "context": chunks,
        "resourceUri": foundry_url,
        "deploymentId": embedding_deployment,
        "modelName": EMBEDDING_MODEL,
        "dimensions": DIMENSIONS,
        "inputs": [{"name": "text", "source": f"{chunks}/content"}],
        "outputs": [{"name": "embedding", "targetName": "vector"}],
    }
    mappings = {
        "chunk": f"{chunks}/content",
        "chunk_vector": f"{chunks}/vector",
        "page_start": f"{chunks}/locationMetadata/pageNumberFrom",
        "page_end": f"{chunks}/locationMetadata/pageNumberTo",
        **{name: f"/document/{name}" for name in METADATA_FIELDS},
    }
    return {
        "name": SKILLSET,
        "skills": [read_and_chunk, embed],
        "cognitiveServices": {
            "@odata.type": "#Microsoft.Azure.Search.AIServicesByIdentity",
            "subdomainUrl": foundry_url,
        },
        "indexProjections": {
            "selectors": [
                {
                    "targetIndexName": INDEX,
                    "parentKeyFieldName": "parent_id",
                    "sourceContext": chunks,
                    "mappings": [{"name": n, "source": s} for n, s in mappings.items()],
                }
            ],
            # Only the chunks go in, not an extra entry for the whole PDF.
            "parameters": {"projectionMode": "skipIndexingParentDocuments"},
        },
    }


def indexer() -> dict:
    return {
        "name": INDEXER,
        "dataSourceName": DATA_SOURCE,
        "skillsetName": SKILLSET,
        "targetIndexName": INDEX,
        "parameters": {
            "batchSize": 1,
            "configuration": {
                # Only the metadata: the skill reads the PDF itself.
                "dataToExtract": "storageMetadata",
                "allowSkillsetToReadFileData": True,
            },
        },
    }


def knowledge_source() -> dict:
    return {
        "name": KNOWLEDGE_SOURCE,
        "kind": "searchIndex",
        "description": "IRAS e-Tax Guides about Singapore GST",
        "searchIndexParameters": {
            "searchIndexName": INDEX,
            "semanticConfigurationName": "semantic",
            "sourceDataFields": [
                {"name": n} for n in ("chunk", "guide_id", "page_start", "page_end")
            ],
        },
    }


def knowledge_base(foundry_url: str, chat_deployment: str, reasoning_effort: str) -> dict:
    return {
        "name": KNOWLEDGE_BASE,
        "knowledgeSources": [{"name": KNOWLEDGE_SOURCE}],
        "models": [
            {
                "kind": "azureOpenAI",
                "azureOpenAIParameters": {
                    "resourceUri": foundry_url,
                    "deploymentId": chat_deployment,
                    "modelName": CHAT_MODEL,
                },
            }
        ],
        "retrievalReasoningEffort": {"kind": reasoning_effort},
        "retrievalInstructions": SEARCH_INSTRUCTIONS,
        "outputMode": "answerSynthesis",  # write an answer, not only return the chunks
        "answerInstructions": ANSWER_INSTRUCTIONS,
    }
