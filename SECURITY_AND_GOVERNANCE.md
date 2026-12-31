# Security and Governance

- The new endpoint requires the existing authenticated read-role dependency. Missing/invalid bearer credentials return 401; a caller without a read role returns 403.
- The caller's bearer token is forwarded to backend REST reads. The agent layer does not substitute an operator/admin identity or elevate privileges.
- No token is included in findings, errors, source metadata, or application logs.
- The backend client uses a configured base URL, request timeouts, schema validation, and structured errors.
- Specialized tool wrappers expose reads only. No agent can call invoice issue, payment create/update/release, reconciliation approve, or reconciliation post.
- Ollama output is restricted to planning hints. Customer identifiers from the model are accepted only when the value occurs literally in the original request. Finance facts always come from backend API responses.
- Backend response errors are classified as business, validation, authorization, or technical. Failure messages do not include raw tokens or response headers.
- Reports preserve currency-separated backend rows and do not aggregate currencies.

The local bearer provider remains a learning implementation. Production use should replace it with an enterprise identity provider and configure secrets through managed secret storage. Investigation contexts are currently in-memory and are not durable audit records.
