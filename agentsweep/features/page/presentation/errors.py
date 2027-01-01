from fastapi_canon.error import NotFound

from agentsweep.features.page.application import AssetMissing

ASSET_MISSING = NotFound(AssetMissing, detail="Not Found")
