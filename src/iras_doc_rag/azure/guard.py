"""The safety check on a question, before anything else sees it:

  1. Prompt Shields (Azure AI Content Safety)   block prompt injection
  2. our own patterns, then Azure Language      mask personal data

With the config's fixes on (configs/azure_fixes.yaml), our own attack check runs before 1, and
our phone pattern replaces Azure's in 2.

Both services are part of our Foundry resource. The models have Prompt Shields too
(infra/azure/safety.tf); those also check the guide texts.
"""

import time

import httpx
from azure.core.credentials import TokenCredential
from azure.core.exceptions import ClientAuthenticationError

from iras_doc_rag.api.cloud import CheckedQuestion
from iras_doc_rag.api.pii import mask_pii
from iras_doc_rag.api.sanitizer import PromptInjection, clean_text
from iras_doc_rag.azure.clients import FOUNDRY_SCOPE, AzureError
from iras_doc_rag.config import AzureConfig

# Azure Language misses these, or takes part of a UEN for a phone number, so ours run first.
OWN_PATTERNS = {"UEN", "PASSPORT"}

# What Azure looks for -> our label. Only these types: with its defaults, Azure also masks "GST"
# as the name of an organisation.
CATEGORIES = {
    "Person": "NAME",
    "PhoneNumber": "PHONE",
    "Email": "EMAIL",
    "Address": "ADDRESS",
    "CreditCardNumber": "CARD",
    "InternationalBankingAccountNumber": "BANK_ACCOUNT",
    "SGNationalRegistrationIdentityCardNumber": "NRIC",  # finds FIN numbers too
    "PassportNumber": "PASSPORT",
}

MAX_TRIES = 3


class SafetyCheck:
    def __init__(
        self,
        endpoint: str,
        credential: TokenCredential,
        http: httpx.Client,
        settings: AzureConfig | None = None,
    ):
        self.endpoint = endpoint.rstrip("/")
        self.credential = credential
        self.http = http
        settings = settings or AzureConfig()
        self.own_attack_check = settings.own_attack_check
        self.own_patterns = OWN_PATTERNS | ({"PHONE"} if settings.own_phone_pattern else set())
        # What Azure Language is asked to find: not what our own patterns already cover.
        self.categories = {
            category: label
            for category, label in CATEGORIES.items()
            if not (label == "PHONE" and settings.own_phone_pattern)
        }

    def __call__(self, text: str) -> CheckedQuestion:
        if self.own_attack_check:
            try:
                text = clean_text(text)  # also removes hidden characters that fool Prompt Shields
            except PromptInjection:
                return CheckedQuestion("", blocked=True)
        if self._is_attack(text):
            return CheckedQuestion("", blocked=True)
        text, own = mask_pii(text, only=self.own_patterns)
        text, found = self._mask(text)
        return CheckedQuestion(text, masked=sorted(set(own) | found))

    def _is_attack(self, text: str) -> bool:
        body = {"userPrompt": text, "documents": []}
        reply = self._post("/contentsafety/text:shieldPrompt?api-version=2024-09-01", body)
        return reply["userPromptAnalysis"]["attackDetected"]

    def _mask(self, text: str) -> tuple[str, set[str]]:
        body = {
            "kind": "PiiEntityRecognition",
            "parameters": {
                "modelVersion": "latest",
                "piiCategories": list(self.categories),
                "stringIndexType": "UnicodeCodePoint",  # positions as Python counts them
                "loggingOptOut": True,  # Azure must not keep the text
            },
            "analysisInput": {"documents": [{"id": "1", "language": "en", "text": text}]},
        }
        results = self._post("/language/:analyze-text?api-version=2024-11-01", body)["results"]
        if results["errors"]:  # never pass on text that wasn't checked
            raise AzureError("Personal data detection failed")
        [document] = results["documents"]
        labels = set()
        # From the end backwards, so replacing one doesn't move the positions still to come.
        for found in sorted(document["entities"], key=lambda e: e["offset"], reverse=True):
            label = self.categories.get(found["category"])
            if label is None:
                continue
            start, end = found["offset"], found["offset"] + found["length"]
            text = f"{text[:start]}[{label}]{text[end:]}"
            labels.add(label)
        return text, labels

    def _post(self, path: str, body: dict) -> dict:
        for attempt in range(1, MAX_TRIES + 1):
            try:
                token = self.credential.get_token(FOUNDRY_SCOPE).token
                reply = self.http.post(
                    self.endpoint + path, json=body, headers={"Authorization": f"Bearer {token}"}
                )
            except (httpx.HTTPError, ClientAuthenticationError) as e:
                raise AzureError(f"The safety check can't be reached: {type(e).__name__}") from e
            if reply.status_code != 429 or attempt == MAX_TRIES:
                break
            time.sleep(float(reply.headers.get("Retry-After", attempt)))
        if not reply.is_success:
            raise AzureError(f"The safety check failed: HTTP {reply.status_code}")
        return reply.json()


def safety_check(settings: AzureConfig | None = None) -> SafetyCheck:
    from iras_doc_rag.azure.clients import azure_setting, credential

    endpoint = azure_setting("azure_foundry_endpoint")
    return SafetyCheck(endpoint, credential(), httpx.Client(timeout=30), settings)
