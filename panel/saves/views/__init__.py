"""View package façade.

The implementation remains in views_legacy during the incremental modularization.
All public names are re-exported here so URLs and external integrations keep their
existing Python and HTTP contracts.
"""

from saves.services.covers import search_cover_candidates as search_cover_candidates
from saves.services.jobs import enqueue_cover_fetch as enqueue_cover_fetch
from saves.services.jobs import enqueue_scan as enqueue_scan
from saves.views_legacy import *  # noqa: F403
