# Integrations
Official docs checked in this milestone:
- https://developer.webull.com/apis/docs/sdk/ and https://developer.webull.com/apis/docs/getting-started/ — official sandbox host and SDK; no authenticated connection or order adapter. Canadian eligibility unresolved.
- https://developer.webull.com/apis/docs/authentication/IndividualApplicationAPI/ — paper sandbox application.
- https://www.alphavantage.co/documentation/ — TIME_SERIES_DAILY compact historical data adapter implemented, tested with HTTP mock only. No live entitlement verified.
- https://www.sec.gov/search-filings/edgar-application-programming-interfaces — public filings reference; not implemented.
- https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/quickstart.mdx — orchestration reference; not implemented.
OpenAI, Anthropic, sentiment, options, congressional, news, earnings, macro and institutional providers absent. No external credential or paid plan is included. API keys must remain local.

## v0.3 verification
Official Webull docs reviewed: https://developer.webull.com/apis/docs/authentication/IndividualApplicationAPI/ and https://developer.webull.com/apis/docs/faq/ identify a separate US sandbox. Canadian account access and permissions remain unverified; no Webull SDK installed, credentials collected, or broker orders sent. Market data subscription/entitlements are distinct: https://developer.webull.com/apis/docs/market-data-api/overview/. No change to prior mocked Alpha Vantage historical adapter. No external agent feeds or model adapters connected. Paid AI budget fixed at zero; no Claude dependency. OpenAI API billing separate from ChatGPT subscription: https://platform.openai.com/pricing/.

## v0.4 update (official docs reviewed)
- Webull: https://developer.webull.com/apis/docs/getting-started/ , https://developer.webull.com/apis/docs/trade-api/account/ , https://developer.webull.com/apis/docs/faq/ . `nexus/webull_paper.py` follows the official SDK sandbox configuration sequence, fixed US sandbox host `api.sandbox.webull.com`, exact account ID and CASH account match, read-only account balance and positions. Tests use mock SDK factories only. SDK not installed or contacted; Canada eligibility remains unverified; no external order methods implemented. Webull advises keeping individual API credentials on the owner's machine, not uploading them to ChatGPT or third-party hosted services.
- SEC: https://www.sec.gov/search-filings/edgar-application-programming-interfaces and https://www.sec.gov/edgar/searchedgar/accessing-edgar-data . `SECSubmissions` performs read-only recent filings metadata lookup with identifying User-Agent, fixed host, no redirect, verified CIK response and timezone-aware acceptance timestamp. HTTP contract mock tested. No direct holdings parser, historical archive traversal or automatic evidence ingestion.
- Bank of Canada Valet reference reviewed: https://www.bankofcanada.ca/valet/docs . No FX adapter/ledger implemented.
- Other data providers, continuous scanning, actual market-data execution, Ollama/OpenAI remain pending. No paid services or credentials were used.

## v0.8 update
- Alpha Vantage intraday polling and OpenAI Responses advisory are opt-in and mock-tested. See README.md and RELEASE_STATUS.md. Official docs: https://www.alphavantage.co/documentation/ and https://developers.openai.com/api/reference/resources/responses/methods/create. No live request was performed.
- Webull official Trading API examples describe v3 sandbox order methods, but the official SDK country list (https://github.com/webull-inc/webull-openapi-python-sdk) does not list Canada. Existing read-only US sandbox diagnostic retained; order mutation remains disabled. Confirm eligibility with Webull directly, never send credentials to ChatGPT or commit them.
