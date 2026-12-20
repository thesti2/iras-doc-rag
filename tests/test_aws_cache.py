"""The DynamoDB answer cache, with a dict standing in for the table."""

from iras_doc_rag.aws.cache import DynamoCache


class FakeDynamo:
    def __init__(self):
        self.items = {}

    def get_item(self, TableName, Key):
        item = self.items.get(Key["key"]["S"])
        return {"Item": item} if item else {}

    def put_item(self, TableName, Item):
        self.items[Item["key"]["S"]] = Item


def test_a_stored_reply_comes_back():
    cache = DynamoCache(FakeDynamo(), "table", ttl_seconds=60)
    assert cache.get("k") is None
    cache.put("k", {"answer": "16 years [1]."})
    assert cache.get("k") == {"answer": "16 years [1]."}


def test_an_expired_reply_is_ignored_even_if_dynamodb_still_has_it():
    cache = DynamoCache(FakeDynamo(), "table", ttl_seconds=-1)
    cache.put("k", {"answer": "old"})
    assert cache.client.items and cache.get("k") is None
