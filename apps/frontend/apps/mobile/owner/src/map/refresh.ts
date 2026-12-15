/**
 * How often a map the owner is watching moves its buses. Trackers report every 5 s, but every read is charged to the
 * API's daily "live" pool (10,000 a user, apart from the allowance sign-in and the other screens use), and a map
 * left open in front costs 3,600 s / interval calls an hour: 180 at 20 s, so eight hours of watching (1,440) leaves
 * room for the web dashboard too. A bus at 50 km/h moves about 280 m between refreshes, plainly visible at the zoom
 * these maps open at.
 */
export const WATCHED_MAP_REFRESH_MS = 20_000;

/**
 * A single bus being followed is read at half that interval, and its trip figures less often: 480 calls an hour, so
 * eight hours of following one bus is 3,840 of the pool. The pin glides between two reads, so it drives, not jumps.
 */
export const FOLLOWED_BUS_REFRESH_MS = 10_000;
export const FOLLOWED_TRIP_REFRESH_MS = 30_000;

/** Home's small map is glanced at between other things rather than watched, so it refreshes less often. */
export const GLANCE_MAP_REFRESH_MS = 30_000;
