# Place cache: a bad place name in owners' messages

The geocoder caches a provider's name for each cell in `fleet.place_cache`, for every tenant at once, for up to the
adapters' TTL (30 days for a name). A crowd-edited map can carry a name that should never reach an owner: abuse, a
lure the adapters' `clean_name` did not catch, or a plainly wrong place. `fleet.place_cache_purge` removes it.

1. Find it. The SMS or screen shows the name; note the provider (`nominatim` or `google`, from `RADA_GEOCODER`).
2. Count first, change nothing: `select fleet.place_cache_purge('<staff id>', 'nominatim', null, null, null,
   '<a piece of the name, 3+ characters>', 30, false);`. A number far above the handful of cells you expect means
   the piece is too short or too common; make it longer. For one known cell, pass its size, lat and lon instead of
   the name (the adapters' `cell_for(lat, lon)`).
3. Apply with a block: the same call with `true`. The block (1..365 days, 30 is a good default) blanks the name and
   stops any worker from caching it again while the provider still serves it, so messages show coordinates. Use
   `0` only when the provider has already fixed the name, so the next miss asks again. A block by cell holds even
   when that cell is not cached right now (it expired, or was pruned): the blocked row is written anyway, so its
   dry run always says 1. A block by name piece can only reach cells that are cached at that moment.
4. Fix it at the source where you can (an OpenStreetMap edit, a Google report); when the block ends the provider's
   answer is cached again.

The call needs a staff id holding `platform_settings` (super or ops), and is audited as `fleet.place_cache_purged`.
Until the staff API exposes it, run it as `rada_api` from the droplet. Expired rows, blocks included, are pruned by
the worker's `fleet.job_prune_place_cache`.
