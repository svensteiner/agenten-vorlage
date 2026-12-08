# Third-party material

Skills adapted from upstream sources keep their license and origin next to the file
(`LICENSE.txt`, `UPSTREAM.json` with repository, commit, hash and changes):

- `agentkit/skills/abweichungsanalyse` from
  [anthropics/knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins), Apache-2.0,
  and [anthropics/financial-services-plugins](https://github.com/anthropics/financial-services-plugins)
  (month-end-closer/skills/variance-commentary, commit 18162e3), Apache-2.0.
- `agentkit/skills/bankabstimmung` from
  [anthropics/knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins)
  (finance/skills/reconciliation, commit dd766e1), Apache-2.0; translated to German and condensed to
  bank reconciliation.
- `agentkit/skills/bmd-import/ntcs-import.md` from
  [krautdawg/apaleo-bmd-export](https://github.com/krautdawg/apaleo-bmd-export) (docs/bmd-format.md and
  docs/bmd-import.md, commit 20b6594), MIT, Copyright (c) 2026 The apaleo-datev-export contributors,
  Copyright (c) 2026 The apaleo-bmd-export contributors; condensed to German BMD NTCS field limits and a
  first-import checklist for agentkit's import file.
- `agentkit/skills/belegeingang` from
  [anthropics/knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins) (small-business/skills/ap-processor), Apache-2.0.
- `agentkit/skills/bookkeeping-review` extended from
  [anthropics/knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins) (finance/skills/journal-entry-prep), Apache-2.0.
- `agentkit/skills/liquiditaetsvorschau` from
  [anthropics/knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins) (cash-flow-snapshot), Apache-2.0,
  and [mohitagw15856/pm-claude-skills](https://github.com/mohitagw15856/pm-claude-skills) (quality checklist of cash-flow-forecast), MIT.
- `agentkit/skills/monatsabschluss` from
  [anthropics/financial-services-plugins](https://github.com/anthropics/financial-services-plugins)
  (month-end-closer/skills/accrual-schedule and roll-forward, commit 18162e3), Apache-2.0; translated
  to German and rewritten for Austrian UGB month-end closing, the computation lives in
  `agentkit/abschluss.py`.
- `agentkit/skills/vergleichsmatrix` from
  [anthropics/knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins), Apache-2.0.
- `agentkit/skills/ki-floskeln` from
  [coreyhaines31/marketingskills](https://github.com/coreyhaines31/marketingskills), MIT.

Code:

- `agentkit/camt.py` from
  [lambdadevelopment/lambda-erp](https://github.com/lambdadevelopment/lambda-erp/blob/b0c85aab3bca65f26fd3179f0b2806e717b32059/lambda_erp/accounting/camt.py),
  Apache-2.0, Copyright 2026 TORUS INVESTMENTS AG; license header and list of changes kept in the file.
- `agentkit/dokumente.py` ports the showZeroes repair from
  [microsoft/markitdown](https://github.com/microsoft/markitdown) (converters/_xlsx_converter.py, commit 34539c8),
  MIT License, Copyright (c) Microsoft Corporation.
- IBAN lengths for AT and DE in `agentkit/kennungen.py` from
  [mdomke/schwifty](https://github.com/mdomke/schwifty) (iban_registry/generated.json, commit 20ea643e), MIT,
  Copyright (c) 2021 Martin Domke.

Patterns only, no code copied: manifest rule sets and prompt conventions from OpenWorker
(coworker/personas/manifest.py, coworker/agents/cowork.py, commit 83dc779); eval semantics from
[promptfoo](https://github.com/promptfoo/promptfoo), [inspect_ai](https://github.com/UKGovernmentBEIS/inspect_ai)
and [autoevals](https://github.com/braintrustdata/autoevals), all MIT.

AgentKit runs inside [OpenWorker](https://github.com/andrewyng/openworker) (MIT), which is
installed separately; no OpenWorker code is copied. PyYAML (MIT) and [pypdf](https://github.com/py-pdf/pypdf) (BSD-3-Clause) are dependencies and keep their own licenses.
