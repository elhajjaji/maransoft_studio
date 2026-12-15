"""Static files that the browser revalidates on every load.

Without a cache directive, browsers keep the old JS and CSS after an update (heuristic
caching): users keep seeing the previous version. `no-cache` lets the browser keep a copy
but check it first (ETag): a new version shows at once, an unchanged file costs a 304.
"""

import os

from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope


class RevalidatedStaticFiles(StaticFiles):
    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers["Cache-Control"] = "no-cache"
        return response
