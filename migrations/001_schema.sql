CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TYPE source_status AS ENUM ('stable','experimental','disabled');
CREATE TYPE source_family AS ENUM ('registre','opendata','annuaire','crawl','lookup','dnc');
CREATE TYPE job_status AS ENUM ('queued','running','done','partial','failed','cancelled');
CREATE TYPE line_type AS ENUM ('mobile','fixed','voip','tollfree','premium','unknown');
CREATE TYPE validation_status AS ENUM ('pending','format_ok','format_ko','lookup_ok','lookup_ko','skipped','stale');
CREATE TYPE dnc_status AS ENUM ('unknown','clear','listed');

CREATE TABLE sources (
    id                   uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    slug                 text NOT NULL UNIQUE,
    display_name         text NOT NULL,
    family               source_family NOT NULL,
    status               source_status NOT NULL DEFAULT 'disabled',
    disabled_reason      text,
    phone_reliability    numeric(3,2) NOT NULL DEFAULT 0.30 CHECK (phone_reliability BETWEEN 0 AND 1),
    identity_reliability numeric(3,2) NOT NULL DEFAULT 0.80 CHECK (identity_reliability BETWEEN 0 AND 1),
    cost_per_call        numeric(10,4) NOT NULL DEFAULT 0,
    rate_per_sec         numeric(6,3) NOT NULL DEFAULT 0.500,
    burst                smallint NOT NULL DEFAULT 2,
    capabilities         text[] NOT NULL DEFAULT '{}',
    max_pages            smallint NOT NULL DEFAULT 3,
    daily_cap            integer,
    created_at           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE provider_usage (
    source_id uuid NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    day       date NOT NULL,
    calls     integer NOT NULL DEFAULT 0,
    errors    integer NOT NULL DEFAULT 0,
    PRIMARY KEY (source_id, day)
);

CREATE TABLE phone_ranges (
    prefix    char(4) PRIMARY KEY,
    operator  text NOT NULL,
    line_type line_type NOT NULL,
    is_active boolean NOT NULL DEFAULT true
);
CREATE INDEX idx_ranges_op ON phone_ranges(operator, line_type);

CREATE TABLE legal_form_codes (
    insee_code text PRIMARY KEY,
    form       text NOT NULL
);

CREATE TABLE search_jobs (
    id              uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    label           text,
    criteria        jsonb NOT NULL,
    status          job_status NOT NULL DEFAULT 'queued',
    pending_tasks   integer NOT NULL DEFAULT 0,
    planned_tasks   integer NOT NULL DEFAULT 0,
    failed_tasks    integer NOT NULL DEFAULT 0,
    raw_count       integer NOT NULL DEFAULT 0,
    prospect_count  integer NOT NULL DEFAULT 0,
    unsupported     text[] NOT NULL DEFAULT '{}',
    error           text,
    created_by      text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    heartbeat_at    timestamptz,
    started_at      timestamptz,
    finished_at     timestamptz,
    idempotency_key text UNIQUE
);
CREATE INDEX idx_jobs_live ON search_jobs(status, heartbeat_at);

CREATE TABLE job_sources (
    job_id    uuid NOT NULL REFERENCES search_jobs(id) ON DELETE CASCADE,
    source_id uuid NOT NULL REFERENCES sources(id),
    planned   integer NOT NULL DEFAULT 0,
    executed  integer NOT NULL DEFAULT 0,
    failed    integer NOT NULL DEFAULT 0,
    PRIMARY KEY (job_id, source_id)
);

CREATE TABLE raw_listings (
    id          bigserial PRIMARY KEY,
    job_id      uuid NOT NULL REFERENCES search_jobs(id) ON DELETE CASCADE,
    source_id   uuid NOT NULL REFERENCES sources(id),
    external_id text NOT NULL,
    payload     jsonb NOT NULL DEFAULT '{}'::jsonb,
    phone_raw   text,
    fetched_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (job_id, source_id, external_id)
);

CREATE TABLE prospects (
    id              uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    fingerprint     text NOT NULL UNIQUE,
    display_name    text,
    legal_name      text,
    siret           text,
    siren           text,
    naf_code        text,
    naf_section     char(1),
    legal_form      text,
    employee_count  integer,
    revenue         bigint,
    website         text,
    website_state   text NOT NULL DEFAULT 'unknown',
    street          text,
    postal_code     text,
    city            text,
    insee_code      text,
    region_code     text,
    dept_code       text,
    country_code    char(2) NOT NULL DEFAULT 'FR',
    lat             numeric(9,6),
    lon             numeric(9,6),
    source_count    integer NOT NULL DEFAULT 0,
    ban_valid       boolean,
    score           numeric(5,2) NOT NULL DEFAULT 0,
    dnc             dnc_status NOT NULL DEFAULT 'unknown',
    dnc_checked_at  timestamptz,
    is_suppressed   boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    last_seen_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_p_geo ON prospects(region_code, dept_code, postal_code);
CREATE INDEX idx_p_naf ON prospects(naf_code);
CREATE INDEX idx_p_score ON prospects(score DESC);
CREATE INDEX idx_p_name ON prospects USING gin (display_name gin_trgm_ops);

CREATE TABLE prospect_sources (
    prospect_id uuid NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
    source_id   uuid NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    PRIMARY KEY (prospect_id, source_id)
);

CREATE TABLE prospect_phones (
    id                  uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    prospect_id         uuid NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
    e164                text NOT NULL UNIQUE,
    raw                 text NOT NULL,
    country_code        char(2) NOT NULL DEFAULT 'FR',
    type                line_type NOT NULL DEFAULT 'unknown',
    carrier             text,
    is_primary          boolean NOT NULL DEFAULT false,
    channel             text NOT NULL DEFAULT 'regex',
    confidence          numeric(4,3) NOT NULL DEFAULT 0.400,
    reliability         numeric(3,2) NOT NULL DEFAULT 0.300,
    independent_sources smallint NOT NULL DEFAULT 1,
    validation          validation_status NOT NULL DEFAULT 'pending',
    validated_at        timestamptz,
    source_id           uuid REFERENCES sources(id),
    created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_ph_prospect ON prospect_phones(prospect_id);
CREATE INDEX idx_ph_state ON prospect_phones(validation, type);

CREATE TABLE job_prospects (
    job_id      uuid NOT NULL REFERENCES search_jobs(id) ON DELETE CASCADE,
    prospect_id uuid NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
    source_id   uuid NOT NULL REFERENCES sources(id),
    first_seen  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, prospect_id)
);

CREATE TABLE domain_crawl (
    domain       text PRIMARY KEY,
    last_checked timestamptz,
    next_due     timestamptz,
    http_status  smallint,
    phones       text[] NOT NULL DEFAULT '{}',
    strategy     text,
    confidence   numeric(4,3),
    fail_count   smallint NOT NULL DEFAULT 0,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_domain_due ON domain_crawl(next_due);

CREATE TABLE dnc_entries (
    e164     text PRIMARY KEY,
    source   text NOT NULL DEFAULT 'import',
    added_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE suppressions (
    id         bigserial PRIMARY KEY,
    e164       text,
    email      text,
    reason     text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_sup_e164 ON suppressions(e164);

CREATE TABLE call_log (
    id          bigserial PRIMARY KEY,
    e164        text NOT NULL,
    prospect_id uuid REFERENCES prospects(id) ON DELETE SET NULL,
    outcome     text NOT NULL,
    called_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_call_e164 ON call_log(e164, called_at DESC);

CREATE TABLE prospect_lists (
    id         uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    name       text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE prospect_list_items (
    list_id     uuid NOT NULL REFERENCES prospect_lists(id) ON DELETE CASCADE,
    prospect_id uuid NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
    PRIMARY KEY (list_id, prospect_id)
);

CREATE TABLE saved_searches (
    id         uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    name       text NOT NULL UNIQUE,
    criteria   jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE exports (
    id          uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    job_id      uuid REFERENCES search_jobs(id) ON DELETE SET NULL,
    filters     jsonb NOT NULL DEFAULT '{}'::jsonb,
    status      text NOT NULL DEFAULT 'queued',
    row_count   integer NOT NULL DEFAULT 0,
    file_path   text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE TABLE audit_log (
    id         bigserial PRIMARY KEY,
    actor      text,
    action     text NOT NULL,
    entity     text,
    entity_id  text,
    meta       jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- ==================== SEED ====================

INSERT INTO legal_form_codes (insee_code, form) VALUES
('1000','ei'),('2110','micro'),('2120','micro'),('2130','micro'),
('5498','sarl'),('5499','sarl'),('5710','sas'),('5720','sasu'),
('5599','sa'),('5505','sa'),('6540','sci'),('6560','sci'),
('5585','snc'),('5699','scp'),('9220','asso'),('9200','asso');

INSERT INTO sources (slug, display_name, family, status, disabled_reason, phone_reliability,
                     identity_reliability, cost_per_call, rate_per_sec, burst, capabilities, max_pages, daily_cap) VALUES
('insee_sirene','INSEE Sirene','registre','stable',NULL,0.05,0.99,0,1.000,2,'{geo,naf,legal_form,employee,created_date}',3,5000),
('annuaire_entreprises','Annuaire des Entreprises (DINUM)','registre','stable',NULL,0.35,0.96,0,1.500,3,'{geo,naf,employee}',3,8000),
('bodacc','BODACC','registre','stable',NULL,0.05,0.92,0,1.000,2,'{geo,created_date}',3,5000),
('decp','Marchés publics DECP','opendata','stable',NULL,0.05,0.90,0,1.000,2,'{geo,naf}',3,5000),
('finess','FINESS','opendata','stable',NULL,0.80,0.50,0,1.000,2,'{geo}',3,5000),
('overpass','OpenStreetMap Overpass','opendata','experimental','instance publique saturée',0.70,0.60,0,0.300,1,'{geo,keyword}',2,3000),

('annuaire_entreprises_docs','Documents RNE (PDF)','crawl','disabled',
 'provider non implémenté — extraction PDF RNE à écrire',0.45,0.90,0,0.300,1,'{domain}',1,500),


('common_crawl_url','Common Crawl URL Index','crawl','experimental','résolution de sites uniquement',0.30,0.55,0,0.500,1,'{domain}',2,2000),
('site_crawler','Crawler de sites','crawl','experimental','dépend de la structure des sites',0.75,0.75,0,0.700,2,'{domain}',1,5000),
('sitemap_crawler','Crawler sitemap','crawl','experimental',NULL,0.65,0.70,0,0.500,1,'{domain}',1,3000),
('wayback_cdx','Wayback CDX','crawl','experimental','rendement faible',0.40,0.55,0,0.300,1,'{domain}',1,2000),
('arcgis_rest','Serveurs ArcGIS publics','opendata','experimental','qualité très variable',0.55,0.55,0,0.300,1,'{domain}',1,1000),
('vies_eu','VIES (TVA UE)','registre','experimental','identité uniquement',0.00,0.97,0,1.000,2,'{vat}',1,500),
('gleif_lei','GLEIF LEI','registre','experimental','couverture faible',0.00,0.93,0,0.800,2,'{geo}',2,1000),
('opencorporates','OpenCorporates','registre','experimental','clé API requise',0.10,0.85,0,0.400,1,'{geo}',2,500),
('companies_house','Companies House (GB)','registre','experimental','clé API requise',0.10,0.90,0,0.400,1,'{geo}',2,600),
('cvr_dk','CVR (DK)','registre','experimental','50 requêtes/jour',0.60,0.85,0,0.200,1,'{keyword}',1,50),
('brreg_no','Brønnøysund (NO)','registre','stable',NULL,0.20,0.90,0,0.400,1,'{geo}',2,1000),
('wikidata','Wikidata SPARQL','opendata','experimental','couverture FR marginale',0.50,0.45,0,0.300,1,'{geo}',2,1000),
('foursquare','Foursquare Places','annuaire','experimental','quota gratuit faible',0.80,0.70,0,2.000,4,'{geo,keyword}',3,900),
('tomtom','TomTom Search','annuaire','experimental','clé gratuite requise',0.78,0.72,0,2.000,4,'{geo,keyword}',3,2500),
('bing_maps','Bing Maps Local','annuaire','experimental','clé gratuite requise',0.78,0.72,0,2.000,4,'{geo,keyword}',3,2500),
('pappers','Pappers API','registre','experimental','payant ~0,003 €/req',0.55,0.95,0.003,2.000,3,'{geo,naf}',2,1000),
('phone_lookup','Twilio Lookup','lookup','disabled','payant, validation seule',1.00,1.00,0.008,20.000,20,'{}',1,20000),
('pagesjaunes','PagesJaunes','annuaire','disabled','Datadome, proxy requis',0.78,0.75,0,0.300,1,'{geo,keyword}',2,NULL),
('google_places','Google Places','annuaire','disabled','payant',0.92,0.80,0.017,10.000,20,'{geo,keyword}',5,5000);

INSERT INTO phone_ranges (prefix, operator, line_type)
SELECT to_char(n,'FM0000'),'Orange','mobile' FROM generate_series(600,608) n ON CONFLICT DO NOTHING;
INSERT INTO phone_ranges (prefix, operator, line_type)
SELECT to_char(n,'FM0000'),'SFR','mobile' FROM generate_series(609,615) n ON CONFLICT DO NOTHING;
INSERT INTO phone_ranges (prefix, operator, line_type)
SELECT to_char(n,'FM0000'),'Bouygues','mobile' FROM generate_series(616,634) n ON CONFLICT DO NOTHING;
INSERT INTO phone_ranges (prefix, operator, line_type)
SELECT to_char(n,'FM0000'),'Free','mobile' FROM generate_series(635,749) n ON CONFLICT DO NOTHING;
INSERT INTO phone_ranges (prefix, operator, line_type)
SELECT to_char(n,'FM0000'),'Orange','mobile' FROM generate_series(750,799) n ON CONFLICT DO NOTHING;
INSERT INTO phone_ranges (prefix, operator, line_type)
SELECT to_char(n,'FM0000'),'Orange','fixed' FROM generate_series(100,599) n ON CONFLICT DO NOTHING;
INSERT INTO phone_ranges (prefix, operator, line_type)
SELECT to_char(n,'FM0000'),'OVH','voip' FROM generate_series(900,989) n ON CONFLICT DO NOTHING;
INSERT INTO phone_ranges (prefix, operator, line_type) VALUES
('0800','divers','tollfree'),('0801','divers','tollfree'),('0802','divers','tollfree'),
('0805','divers','tollfree'),('0890','divers','premium'),('0899','divers','premium')
ON CONFLICT DO NOTHING;