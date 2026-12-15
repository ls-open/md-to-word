# CSL engine

`md_to_word.csl` is the project's own CSL 1.0 citation engine. Its historical
starting point was [citeproc-py 0.12.2](https://github.com/brechtm/citeproc-py)
(BSD-2-Clause-Views, see `LICENSE`); the source is now maintained directly as
first-party code, not as a vendored dependency with runtime patches.

- `model.py` contains the CSL evaluation model: variables, names, dates,
  groups, choose/substitute, sorting and layout.
- `profile.py` reads style facts once (`StyleProfile`).
- `disambiguation.py` implements the CSL disambiguation stages.
- `output.py` contains run-level output normalization (numeric/year collapsing,
  punctuation, year suffix, narrative conversion, page-range expansion and the
  number column).
- `sort_policy.py` contains GB/T 7714 language grouping, which CSL itself does
  not express.
- `formatter/segments.py` is the structured `(text, format)` output path; the
  Word writer consumes these runs directly. There is no HTML serialization step.
- `features.py` is the capability gate for CSL constructs this engine does not
  support.
- `data/locales/*.xml` is the bundled CSL locale set (CC BY-SA 3.0; see
  `THIRD_PARTY_NOTICES.md` at the repository root).

The public citation API and document-level orchestration live in
`md_to_word.transform.citations`; parsing BibTeX/CSL-JSON into entries stays in
`md_to_word.transform.biblio`. Behavior is locked by the project's citation
tests and the citeproc-js differential suite under `tools/citeproc-compat/`.

License and provenance attribution are kept in `LICENSE` and
`THIRD_PARTY_NOTICES.md`.
