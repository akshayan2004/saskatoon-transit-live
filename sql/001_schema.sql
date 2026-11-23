-- Saskatoon Transit logger schema.
-- Runs automatically on the first start of an empty Postgres volume
-- (mounted into /docker-entrypoint-initdb.d by docker-compose.yml).
-- All times are timestamptz (UTC inside). Saskatoon is on America/Regina
-- (CST all year, no DST): convert with AT TIME ZONE 'America/Regina'.

-- One row per feed download, successful or not. Used to find gaps in the data.
CREATE TABLE feed_fetches (
    id           bigserial    PRIMARY KEY,
    feed         text         NOT NULL,          -- vehicle_positions | trip_updates
    fetched_at   timestamptz  NOT NULL,
    header_ts    timestamptz,                    -- feed header timestamp
    entities     integer,
    bytes        integer,
    rows_written integer,
    error        text                            -- NULL when the fetch worked
);
CREATE INDEX feed_fetches_feed_time ON feed_fetches (feed, fetched_at);

-- One row per bus per position report. Polling faster than a bus reports
-- returns the same (vehicle_id, reported_at) again: the primary key drops it.
CREATE TABLE vehicle_positions (
    vehicle_id            text              NOT NULL,  -- internal id, e.g. 3714
    reported_at           timestamptz       NOT NULL,  -- vehicle.timestamp
    vehicle_label         text,                        -- bus number on the bus, e.g. 1714
    trip_id               text,
    route_id              text,                        -- internal id: join static routes for the name
    direction_id          smallint,                    -- non-standard values (e.g. 105)
    start_date            date,                        -- service date of the trip
    latitude              double precision  NOT NULL,
    longitude             double precision  NOT NULL,
    bearing               real,                        -- degrees
    speed_mps             real,                        -- metres per second
    odometer_m            double precision,
    stop_id               text,
    current_stop_sequence integer,
    current_status        smallint,                    -- 0 incoming, 1 stopped, 2 in transit
    fetched_at            timestamptz       NOT NULL,
    PRIMARY KEY (vehicle_id, reported_at)
);
CREATE INDEX vehicle_positions_route_time ON vehicle_positions (route_id, reported_at);
CREATE INDEX vehicle_positions_time ON vehicle_positions (reported_at);

-- One row per scheduled stop event (service date, trip, stop), updated in place
-- on every poll. The last real-time prediction before the stop leaves the feed
-- approximates the actual arrival.
CREATE TABLE stop_predictions (
    start_date              date         NOT NULL,
    trip_id                 text         NOT NULL,
    stop_sequence           integer      NOT NULL,
    stop_id                 text,
    route_id                text,
    vehicle_id              text,
    is_realtime             boolean      NOT NULL,  -- false: no bus assigned, times are just the schedule
    is_modified_trip        boolean      NOT NULL,  -- trip is on a detour (GTFS-RT modified_trip)
    skipped                 boolean      NOT NULL,  -- stop skipped (detour)
    scheduled_arrival       timestamptz,
    first_predicted_arrival timestamptz,            -- first real-time prediction seen
    predicted_arrival       timestamptz,            -- latest prediction
    predicted_departure     timestamptz,
    arrival_delay_s         integer GENERATED ALWAYS AS
                                (EXTRACT(EPOCH FROM predicted_arrival - scheduled_arrival)::integer) STORED,
    first_seen_at           timestamptz  NOT NULL,
    last_seen_at            timestamptz  NOT NULL,
    updates                 integer      NOT NULL DEFAULT 1,
    PRIMARY KEY (start_date, trip_id, stop_sequence)
);
CREATE INDEX stop_predictions_route_sched ON stop_predictions (route_id, scheduled_arrival);
CREATE INDEX stop_predictions_stop_sched ON stop_predictions (stop_id, scheduled_arrival);
