# `app/providers/` Specification

## Plugin contract

Every provider subclasses `PaperProvider`, declares a unique string `name`,
and implements:

```python
fetch_latest(tag: str, limit: int) -> list[dict[str, Any]]
```

The output is provider-independent and contains:

- `title: str`
- `authors: list[str]`
- `abstract: str`
- `url: str`
- `published: str`
- `source_id: str`
- `source: str` (the provider's registered name)

## Registry and selection

- `base.py`: abstract provider interface.
- `registry.py`: process-local `REGISTRY` mapping and duplicate-safe
  `register(provider)` function.
- `__init__.py`: registers `ArxivProvider()` and exposes `get_provider(name)`.
- `arxiv.py`: requests the arXiv Atom API and normalizes its feed entries.

The paper route selects the provider from `PAPER_PROVIDER`. Unknown provider
names currently raise a registry `KeyError`; add route-level error handling
if this behavior needs a client-facing response.

## arXiv adapter behavior

The adapter calls the arXiv query endpoint using `cat:<tag>`, submitted-date
descending order, the supplied maximum result count, and a bounded request
timeout. It parses Atom namespace elements, trims and collapses whitespace,
handles entries with no authors, and selects an alternate link when
available. Paper responses are fetched live and are not cached or saved.

## Adding a provider

1. Add a module that implements `PaperProvider` and returns the unified paper
   fields.
2. Register one instance in `app/providers/__init__.py`.
3. Configure `PAPER_PROVIDER` to that provider name and add provider tests.

Provider credentials, if ever needed, must be supplied through environment
configuration or a secret manager, never committed to source or stored in
provider code.
