-- Static GTFS schedule (routes, stops, trips, stop times, calendar, shapes),
-- loaded by `python -m src.load_static` from the City of Saskatoon open data
-- catalogue. Rows are upserted by their GTFS key and never deleted, so trips
-- from an older schedule stay available for joining to logged real-time data.
-- version_id = the most recent load that contained the row.

CREATE TABLE gtfs_versions (
    version_id     serial       PRIMARY KEY,
    loaded_at      timestamptz  NOT NULL DEFAULT now(),
    content_sha256 text         NOT NULL,   -- hash of all downloaded CSVs: unchanged data is not reloaded
    calendar_start date,
    calendar_end   date,
    row_counts     jsonb        NOT NULL
);

CREATE TABLE gtfs_agency (            -- replaced on every load (one row, no agency_id)
    agency_id       text,
    agency_name     text,
    agency_url      text,
    agency_timezone text,
    agency_lang     text,
    agency_phone    text,
    agency_fare_url text,
    version_id      integer NOT NULL REFERENCES gtfs_versions
);

CREATE TABLE gtfs_routes (
    route_id         text PRIMARY KEY,
    agency_id        text,
    route_short_name text,                -- the number on the bus, e.g. 9
    route_long_name  text,
    route_desc       text,
    route_type       smallint,
    route_url        text,
    route_color      text,
    route_text_color text,
    version_id       integer NOT NULL REFERENCES gtfs_versions
);

CREATE TABLE gtfs_stops (
    stop_id             text PRIMARY KEY,
    stop_code           text,
    stop_name           text,
    stop_desc           text,
    stop_lat            double precision,
    stop_lon            double precision,
    zone_id             text,
    stop_url            text,
    location_type       smallint,
    parent_station      text,
    stop_timezone       text,
    wheelchair_boarding smallint,
    version_id          integer NOT NULL REFERENCES gtfs_versions
);

CREATE TABLE gtfs_calendar (          -- service_id is reused between schedules: key includes start_date
    service_id text     NOT NULL,
    start_date date     NOT NULL,
    end_date   date     NOT NULL,
    monday     smallint NOT NULL,
    tuesday    smallint NOT NULL,
    wednesday  smallint NOT NULL,
    thursday   smallint NOT NULL,
    friday     smallint NOT NULL,
    saturday   smallint NOT NULL,
    sunday     smallint NOT NULL,
    version_id integer  NOT NULL REFERENCES gtfs_versions,
    PRIMARY KEY (service_id, start_date)
);

CREATE TABLE gtfs_trips (
    trip_id               text PRIMARY KEY,
    route_id              text,
    service_id            text,
    trip_headsign         text,
    trip_short_name       text,
    direction_id          smallint,       -- 0/1 here; the real-time feed sends other values
    block_id              text,
    shape_id              text,
    wheelchair_accessible smallint,
    bikes_allowed         smallint,
    version_id            integer NOT NULL REFERENCES gtfs_versions
);
CREATE INDEX gtfs_trips_route ON gtfs_trips (route_id);

CREATE TABLE gtfs_stop_times (
    trip_id             text    NOT NULL,
    stop_sequence       integer NOT NULL,
    stop_id             text,
    arrival_time        text,             -- HH:MM:SS, can pass 24:00:00 for after-midnight trips
    departure_time      text,
    arrival_s           integer GENERATED ALWAYS AS (
                            split_part(arrival_time, ':', 1)::integer * 3600
                          + split_part(arrival_time, ':', 2)::integer * 60
                          + split_part(arrival_time, ':', 3)::integer) STORED,
    stop_headsign       text,
    pickup_type         smallint,
    drop_off_type       smallint,
    shape_dist_traveled double precision,
    timepoint           smallint,
    version_id          integer NOT NULL REFERENCES gtfs_versions,
    PRIMARY KEY (trip_id, stop_sequence)
);
CREATE INDEX gtfs_stop_times_stop ON gtfs_stop_times (stop_id);

CREATE TABLE gtfs_shapes (
    shape_id            text             NOT NULL,
    shape_pt_sequence   integer          NOT NULL,
    shape_pt_lat        double precision NOT NULL,
    shape_pt_lon        double precision NOT NULL,
    shape_dist_traveled double precision,
    version_id          integer          NOT NULL REFERENCES gtfs_versions,
    PRIMARY KEY (shape_id, shape_pt_sequence)
);
