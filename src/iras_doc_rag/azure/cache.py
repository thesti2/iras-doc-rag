"""Answer cache in Cosmos DB, shared by all copies of the Azure Function.

Stores the finished JSON reply under the same key as the local cache (api/cache.py): a hash of
the masked question, the conversation and the filters. Entries expire after the time set in
infra/azure/cache.tf; Cosmos DB never returns an expired one.
"""

from azure.cosmos import ContainerProxy
from azure.cosmos.exceptions import CosmosResourceNotFoundError


class CosmosCache:
    def __init__(self, container: ContainerProxy):
        self.container = container

    def get(self, key: str) -> dict | None:
        try:
            return self.container.read_item(key, partition_key=key)["reply"]
        except CosmosResourceNotFoundError:
            return None

    def put(self, key: str, reply: dict) -> None:
        self.container.upsert_item({"id": key, "reply": reply})
