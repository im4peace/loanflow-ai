# Dependency licence review (2026-12-22)

LoanFlow AI is released under the **MIT License** (`LICENSE`, copyright 2026 Kaishar Imam). This review reads the declared licence metadata
of every package pinned in `requirements-dev.lock` from an installed environment. It is a good-faith engineering review, **not legal advice**;
declared metadata can be wrong or incomplete, and transitive packages can change on every lock refresh. Re-run before any redistribution.

## Result
No package carries a strong-copyleft (GPL/AGPL/LGPL/SSPL) or non-commercial licence. All are permissive except two weak-copyleft MPL-2.0
packages, which only require that modifications to **those files** stay under MPL-2.0 (nothing is modified or vendored here).

| Licence family | Packages (examples) | Obligation when redistributing |
|---|---|---|
| MIT / MIT-0 / 0BSD | fastapi, pydantic, langgraph, langchain-core, argon2-cffi, uvicorn-adjacent (h11, anyio), ruff, pytest | keep the copyright and licence notice |
| BSD-2 / BSD-3 | starlette, uvicorn, httpx, pandas, numpy, altair, websockets, jinja2, click | keep notice; no endorsement |
| Apache-2.0 | **streamlit**, requests, python-multipart, pyarrow, opentelemetry-api, tzdata, tenacity, watchdog, coverage | keep notice and NOTICE files; state changes |
| MIT-CMU (HPND-style) | pillow | keep notice |
| PSF-2.0 | typing-extensions | keep notice |
| **MPL-2.0** | certifi, meteorjson | file-level copyleft on the packages' own source; unmodified use is fine; provide the MPL source/notice if you ship them |
| Dual (`A OR B`) | sniffio, packaging, ormsgpack | choose the permissive option |

Notes
* `numpy` ships a composite SPDX expression (BSD-3-Clause, 0BSD, MIT, Zlib, CC0-1.0), all permissive.
* `httpx2-jsfetch` appears in the lock behind an environment marker (Pyodide only) and is not installed on desktop platforms.
* Core runtime (`requirements.lock`): pydantic (MIT), langgraph (MIT) and their transitive packages, tzdata (Apache-2.0). FastAPI, Streamlit and
  their dependencies are **optional extras** and are absent from the core lock (enforced by a governance test).
* Redistribution (e.g. a container image) should include a third-party notices bundle; none is generated yet (Phase 5 item).
* Fonts/icons: the UI uses Streamlit's bundled Material Symbols (Apache-2.0) and system fonts; the logo is original.
