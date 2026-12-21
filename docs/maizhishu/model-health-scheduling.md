# Periodic model health checks

`mzs_check_models` is the controlled periodic entry point. It selects registered endpoints only, probes the configured endpoint using the existing outbound allowlist and credential resolution, stores sanitized `ModelCheck` results, and marks bound projects for revalidation when the check fails or the observed model version/capabilities drift. It does not scan arbitrary networks or enqueue business-panel jobs.

When `deploy/mzs/` is not part of the change, schedule the command in the existing Django application container (or an equivalent one-shot management container). For example, run every five minutes with the application's normal environment and database access:

```cron
*/5 * * * * cd /path/to/label-studio && .venv/bin/python label_studio/manage.py mzs_check_models >> /var/log/label-studio/mzs-model-checks.log 2>&1
```

Use a single scheduler instance per deployment to avoid duplicate outbound probes. If multiple scheduler replicas are necessary, wrap the invocation in the deployment's distributed lock mechanism. `--organization <id>` scopes the check; `--include-disabled` is intended for explicit operator diagnostics rather than routine scheduling. A healthy result with an unchanged revision keeps current bindings valid; failures and drift require an explicit compatibility check/rebind before prelabeling resumes.
