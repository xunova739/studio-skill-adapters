# OneDay compatibility checklist

Use this checklist during read-only inspection. A remembered platform rule is
`unknown` until current project or platform evidence supports it.

## Runtime and build

- supported React/TypeScript and Webpack versions;
- `webpack serve` entry, WebContainer-compatible dev-server version and host;
- router behavior under preview prefixes and page refresh;
- development versus production mode;
- `publicPath`, HTML output, CSS, fonts, images, and external CDN behavior;
- current port discovery and proxy behavior rather than an inherited fixed port;
- iframe/global injection timing and fail-closed behavior.

## SDK and composition

- current `@ali/oneday-frontend-sdk` availability, version, import/external model,
  and injection shape;
- exactly one company client enters through the company composition root;
- product pages and domain modules do not import the company SDK;
- Adapter capability is narrow: query projections, dedicated RPC, private files,
  and explicitly approved external integrations;
- missing company injection denies company mode instead of selecting Mock.

## Database and identity

- OneDay Cloud is enabled by an authorized environment owner;
- Migration history is append-only and reviewed; ordering and dependencies are
  verified before application;
- real BUC/JWT Claim samples are handled as sensitive environment evidence;
- identity mapping, RLS, views, and dedicated RPCs use the confirmed subject;
- commands cover idempotency, concurrency, stable errors, audit, events, tasks,
  notifications, and compensation required by the product contract;
- generated database types are produced only after the approved schema is applied.

## Private files and external services

- private Storage bucket, MIME/size rules, CORS, opaque object paths, checksums, processing
  states, retry, quarantine, and cleanup ownership;
- upload intent and finalize operations are authorized and idempotent;
- preview/download access is re-authorized and short-lived;
- OCR/PDF, AI, Bot, calendar, Workflow, and other services have explicit Ports,
  timeouts, retry/compensation, audit, and degradation behavior;
- candidates or other non-users are not accidentally treated as authenticated
  recipients merely because an external communication channel exists.

## Evidence classification

| Status | Meaning |
|---|---|
| `compatible` | Current code/config and focused evidence meet the requirement. |
| `local-gap` | Safe repository work remains before company integration. |
| `company-only` | Requires authorized OneDay/company environment action. |
| `conflict` | Generic platform guidance contradicts the project contract or current evidence. |
| `unknown` | Version-sensitive or unavailable facts require fresh confirmation. |
