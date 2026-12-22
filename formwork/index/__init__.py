"""Full-text search. Depends on core only."""

from .fts import Hit, SearchIndex, SqliteFtsIndex, attach

__all__ = ["Hit", "SearchIndex", "SqliteFtsIndex", "attach"]
