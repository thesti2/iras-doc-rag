"""Answer cache in DynamoDB, shared by all copies of the Lambda function.

Stores the finished JSON reply under the same key as the local cache (api/cache.py): a hash of
the masked question, the conversation and the filters.
"""

import json
import time
from typing import Any


class DynamoCache:
    def __init__(self, client: Any, table: str, ttl_seconds: int):
        self.client = client
        self.table = table
        self.ttl_seconds = ttl_seconds

    def get(self, key: str) -> dict | None:
        item = self.client.get_item(TableName=self.table, Key={"key": {"S": key}}).get("Item")
        # DynamoDB can take a day or two to delete expired entries, so check the time here.
        if item is None or int(item["expires_at"]["N"]) <= time.time():
            return None
        return json.loads(item["reply"]["S"])

    def put(self, key: str, reply: dict) -> None:
        self.client.put_item(
            TableName=self.table,
            Item={
                "key": {"S": key},
                "reply": {"S": json.dumps(reply)},
                "expires_at": {"N": str(int(time.time()) + self.ttl_seconds)},
            },
        )
