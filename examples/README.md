# Example agents

Synthetic bundles for trying the file-first audit. Drag either folder onto the AQA web UI.

| Folder | Expected result |
|---|---|
| `clinic-secretary/` | No failed checks and a high static quality score: a model bundle. |
| `clinic-secretary-defective/` | Fails: the manifest's `prompts/system.md` is missing, `tools/book-appointment.json` is malformed, and the scheduling skill is empty. |

No real patient data. Nothing here is executed by AQA.
