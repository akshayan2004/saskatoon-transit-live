"""SQL for the API. Static GTFS rows are never deleted (see sql/002_static_gtfs.sql),
so schedule queries keep only rows from the newest load: CURRENT_VERSION."""

CURRENT_VERSION = "(SELECT max(version_id) FROM gtfs_versions)"

LAST_OK_FETCH = """
SELECT max(fetched_at) AS last_ok
FROM feed_fetches
WHERE feed = %(feed)s AND error IS NULL
"""

ROUTES = f"""
SELECT route_id, route_short_name, route_long_name, route_color, route_text_color
FROM gtfs_routes
WHERE version_id = {CURRENT_VERSION}
ORDER BY length(route_short_name), route_short_name
"""

ROUTE = f"""
SELECT route_id, route_short_name, route_long_name, route_color, route_text_color
FROM gtfs_routes
WHERE route_id = %(route_id)s AND version_id = {CURRENT_VERSION}
"""

# One row per shape a route uses (main path per direction, plus detour or short-turn
# variants), most-used first.
ROUTE_SHAPES = f"""
SELECT shape_id, direction_id,
       mode() WITHIN GROUP (ORDER BY trip_headsign) AS headsign,
       count(*) AS trips
FROM gtfs_trips
WHERE route_id = %(route_id)s AND shape_id IS NOT NULL AND version_id = {CURRENT_VERSION}
GROUP BY shape_id, direction_id
ORDER BY trips DESC, shape_id
"""

SHAPE_POINTS = """
SELECT shape_id, shape_pt_lat AS lat, shape_pt_lon AS lon
FROM gtfs_shapes
WHERE shape_id = ANY(%(shape_ids)s)
ORDER BY shape_id, shape_pt_sequence
"""

ROUTE_STOPS = f"""
SELECT DISTINCT s.stop_id, s.stop_code, s.stop_name, s.stop_lat AS lat, s.stop_lon AS lon
FROM gtfs_trips t
JOIN gtfs_stop_times st ON st.trip_id = t.trip_id
JOIN gtfs_stops s ON s.stop_id = st.stop_id
WHERE t.route_id = %(route_id)s AND t.version_id = {CURRENT_VERSION}
  AND s.stop_lat IS NOT NULL
ORDER BY s.stop_name, s.stop_id
"""

STOPS = f"""
SELECT stop_id, stop_code, stop_name, stop_lat AS lat, stop_lon AS lon
FROM gtfs_stops
WHERE version_id = {CURRENT_VERSION} AND stop_lat IS NOT NULL
ORDER BY stop_id
"""

STOP = f"""
SELECT stop_id, stop_code, stop_name, stop_lat AS lat, stop_lon AS lon
FROM gtfs_stops
WHERE stop_id = %(stop_id)s AND version_id = {CURRENT_VERSION}
"""

STOP_ROUTES = f"""
SELECT DISTINCT r.route_id, r.route_short_name, r.route_long_name, r.route_color, r.route_text_color,
       length(r.route_short_name) AS name_len
FROM gtfs_stop_times st
JOIN gtfs_trips t ON t.trip_id = st.trip_id
JOIN gtfs_routes r ON r.route_id = t.route_id
WHERE st.stop_id = %(stop_id)s AND t.version_id = {CURRENT_VERSION}
ORDER BY name_len, r.route_short_name
"""

# Latest report per bus, if it reported within the last %(max_age_s)s seconds.
LIVE_VEHICLES = """
WITH latest AS (
    SELECT DISTINCT ON (vehicle_id) *
    FROM vehicle_positions
    WHERE reported_at > now() - make_interval(secs => %(max_age_s)s)
      AND (%(route_id)s::text IS NULL OR route_id = %(route_id)s)
    ORDER BY vehicle_id, reported_at DESC
)
SELECT v.vehicle_id, v.vehicle_label, v.trip_id, v.route_id,
       r.route_short_name, r.route_color, r.route_text_color, t.trip_headsign AS headsign,
       v.latitude AS lat, v.longitude AS lon, v.bearing, v.speed_mps, v.reported_at,
       EXTRACT(EPOCH FROM now() - v.reported_at)::integer AS age_s
FROM latest v
LEFT JOIN gtfs_routes r ON r.route_id = v.route_id
LEFT JOIN gtfs_trips t ON t.trip_id = v.trip_id
ORDER BY r.route_short_name NULLS LAST, v.vehicle_label
"""

# Upcoming arrivals at a stop from the newest trip-updates snapshot. A stop event
# is still upcoming only while it is in the feed: once the bus passes, it drops out
# and its last_seen_at stops moving. The 3 h window keeps the index scan short.
STOP_ARRIVALS = """
SELECT p.trip_id, coalesce(p.route_id, t.route_id) AS route_id,
       r.route_short_name, r.route_color, r.route_text_color, t.trip_headsign AS headsign,
       p.vehicle_id, p.is_realtime, p.skipped,
       p.scheduled_arrival, p.predicted_arrival, p.arrival_delay_s AS delay_s,
       coalesce(p.predicted_arrival, p.scheduled_arrival) AS expected_arrival
FROM stop_predictions p
LEFT JOIN gtfs_trips t ON t.trip_id = p.trip_id
LEFT JOIN gtfs_routes r ON r.route_id = coalesce(p.route_id, t.route_id)
WHERE p.stop_id = %(stop_id)s
  AND p.last_seen_at = %(as_of)s
  AND p.scheduled_arrival > now() - interval '3 hours'
  AND coalesce(p.predicted_arrival, p.scheduled_arrival) >= now() - interval '1 minute'
ORDER BY expected_arrival, p.trip_id
LIMIT %(limit)s
"""
