-- An incident database as v2.0.0-beta.1 left it (schema 3). Synthetic records only.
-- Written by generate.py (next to this file) running the released beta.1 code; do not edit by hand.
BEGIN TRANSACTION;
CREATE TABLE delivery_attempts (
        attempt_seq INTEGER PRIMARY KEY,
        outbox_id INTEGER NOT NULL REFERENCES outbox (outbox_id),
        attempt INTEGER NOT NULL,
        lease_owner TEXT NOT NULL,
        started_utc TEXT NOT NULL,
        finished_utc TEXT,
        outcome TEXT NOT NULL,
        detail TEXT
    );
INSERT INTO "delivery_attempts" VALUES(1,2,1,'worker-beta1','2026-11-16T09:50:25.000000Z','2026-11-16T09:50:25.000000Z','retry','HTTP 502');
INSERT INTO "delivery_attempts" VALUES(2,4,1,'worker-beta1','2026-11-16T09:50:25.000000Z','2026-11-16T09:50:25.000000Z','sent','sent');
INSERT INTO "delivery_attempts" VALUES(3,5,1,'worker-beta1','2026-11-16T09:50:25.000000Z','2026-11-16T09:50:25.000000Z','permanent','HTTP 401, error 401: Unauthorized');
INSERT INTO "delivery_attempts" VALUES(4,7,1,'worker-beta1','2026-11-16T09:50:25.000000Z','2026-11-16T09:50:25.000000Z','sent','sent');
INSERT INTO "delivery_attempts" VALUES(5,3,1,'worker-died','2026-11-16T09:50:25.000000Z',NULL,'started',NULL);
CREATE TABLE incident_annotations (
        annotation_seq INTEGER PRIMARY KEY,
        evidence_id TEXT NOT NULL UNIQUE,
        incident_id TEXT NOT NULL REFERENCES incidents (incident_id),
        kind TEXT NOT NULL,
        status TEXT NOT NULL,
        producer TEXT NOT NULL,
        producer_revision TEXT NOT NULL,
        applicability TEXT NOT NULL,
        observed_utc TEXT NOT NULL,
        recorded_utc TEXT NOT NULL,
        payload TEXT NOT NULL CHECK (length(payload) <= 8192)
    );
CREATE TABLE incident_evidence (
        evidence_seq INTEGER PRIMARY KEY,
        incident_id TEXT NOT NULL REFERENCES incidents (incident_id),
        observation_id TEXT NOT NULL REFERENCES observations (observation_id),
        episode_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        phase TEXT NOT NULL,
        severity TEXT NOT NULL,
        observed_utc TEXT NOT NULL,
        reason TEXT NOT NULL,
        payload TEXT NOT NULL CHECK (length(payload) <= 8192)
    );
INSERT INTO "incident_evidence" VALUES(1,'inc-smoke-queued','hazard-0b54c33bcaa7c04f64fe98c9.entered','hazard-0b54c33bcaa7c04f64fe98c9','scene.fire_smoke_candidate','entered','warning','2026-11-16T09:00:00.000000Z','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','{"kind":"scene.fire_smoke_candidate","severity":"warning","primary_signal":false,"evidence_ids":["scene-beta1-1.observed","scene-beta1-2.observed"],"first_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":100},"last_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":100},"observed_mono_ns":1000000000,"observed_utc":"2026-11-16T09:00:00Z","people_count":0,"reason":"2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm"}');
INSERT INTO "incident_evidence" VALUES(2,'inc-smoke-retrying','hazard-fb2ef2ce1fac5b6adc6b6f18.entered','hazard-fb2ef2ce1fac5b6adc6b6f18','scene.fire_smoke_candidate','entered','warning','2026-11-16T09:10:00.000000Z','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','{"kind":"scene.fire_smoke_candidate","severity":"warning","primary_signal":false,"evidence_ids":["scene-beta1-3.observed","scene-beta1-4.observed"],"first_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":200},"last_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":200},"observed_mono_ns":601000000000,"observed_utc":"2026-11-16T09:10:00Z","people_count":0,"reason":"2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm"}');
INSERT INTO "incident_evidence" VALUES(3,'inc-smoke-in-flight','hazard-abff84d3b92d45e30851a3b3.entered','hazard-abff84d3b92d45e30851a3b3','scene.fire_smoke_candidate','entered','warning','2026-11-16T09:20:00.000000Z','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','{"kind":"scene.fire_smoke_candidate","severity":"warning","primary_signal":false,"evidence_ids":["scene-beta1-5.observed","scene-beta1-6.observed"],"first_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":300},"last_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":300},"observed_mono_ns":1201000000000,"observed_utc":"2026-11-16T09:20:00Z","people_count":0,"reason":"2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm"}');
INSERT INTO "incident_evidence" VALUES(4,'inc-smoke-sent','hazard-8bfe23328362f971040f05e8.entered','hazard-8bfe23328362f971040f05e8','scene.fire_smoke_candidate','entered','warning','2026-11-16T09:30:00.000000Z','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','{"kind":"scene.fire_smoke_candidate","severity":"warning","primary_signal":false,"evidence_ids":["scene-beta1-7.observed","scene-beta1-8.observed"],"first_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":400},"last_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":400},"observed_mono_ns":1801000000000,"observed_utc":"2026-11-16T09:30:00Z","people_count":0,"reason":"2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm"}');
INSERT INTO "incident_evidence" VALUES(5,'inc-smoke-dead','hazard-785b7c39e38a1e34bf0e0d89.entered','hazard-785b7c39e38a1e34bf0e0d89','scene.fire_smoke_candidate','entered','warning','2026-11-16T09:40:00.000000Z','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','{"kind":"scene.fire_smoke_candidate","severity":"warning","primary_signal":false,"evidence_ids":["scene-beta1-9.observed","scene-beta1-10.observed"],"first_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":500},"last_source":{"camera_id":"cam-1","boot_id":"boot-beta1","run_id":"run-beta1","stream_epoch":1,"frame_seq":500},"observed_mono_ns":2401000000000,"observed_utc":"2026-11-16T09:40:00Z","people_count":0,"reason":"2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm"}');
INSERT INTO "incident_evidence" VALUES(6,'inc-door-queued','zone-door-1.entered','zone-door-1','zone.restricted_entry','entered','warning','2026-11-16T09:50:00.000000Z','confirmed track 1 in restricted zone ''door'' for 1.0 s (threshold 1 s); identity not considered','{"synthetic": true}');
INSERT INTO "incident_evidence" VALUES(7,'inc-yard-sent','zone-yard-1.entered','zone-yard-1','zone.restricted_entry','entered','warning','2026-11-16T09:50:05.000000Z','confirmed track 1 in restricted zone ''yard'' for 1.0 s (threshold 1 s); identity not considered','{"synthetic": true}');
INSERT INTO "incident_evidence" VALUES(8,'inc-yard-sent','zone-yard-1.ended','zone-yard-1','zone.restricted_entry','ended','warning','2026-11-16T09:50:25.000000Z','confirmed track 1 in restricted zone ''yard'' for 1.0 s (threshold 1 s); identity not considered','{"synthetic": true}');
CREATE TABLE incident_snapshots (
        incident_id TEXT PRIMARY KEY REFERENCES incidents (incident_id),
        observation_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('saved', 'missing', 'pruned')),
        reason TEXT,
        camera_id TEXT NOT NULL,
        boot_id TEXT NOT NULL,
        run_id TEXT NOT NULL,
        stream_epoch INTEGER NOT NULL,
        frame_seq INTEGER NOT NULL,
        ingest_utc TEXT,
        source_time_quality TEXT,
        source_pts INTEGER,
        width INTEGER,
        height INTEGER,
        file_name TEXT,
        bytes INTEGER,
        sha256 TEXT,
        recorded_utc TEXT NOT NULL,
        pruned_utc TEXT,
        CHECK ((state = 'missing') = (file_name IS NULL))
    );
CREATE TABLE incident_transitions (
        transition_seq INTEGER PRIMARY KEY,
        incident_id TEXT NOT NULL REFERENCES incidents (incident_id),
        from_status TEXT,
        to_status TEXT NOT NULL,
        revision INTEGER NOT NULL,
        actor TEXT NOT NULL,
        reason TEXT NOT NULL,
        at_utc TEXT NOT NULL
    );
INSERT INTO "incident_transitions" VALUES(1,'inc-smoke-queued',NULL,'open',1,'rule:hazard-0b54c33bcaa7c04f64fe98c9.entered','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','2026-11-16T09:00:00.000000Z');
INSERT INTO "incident_transitions" VALUES(2,'inc-smoke-retrying',NULL,'open',1,'rule:hazard-fb2ef2ce1fac5b6adc6b6f18.entered','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','2026-11-16T09:10:00.000000Z');
INSERT INTO "incident_transitions" VALUES(3,'inc-smoke-in-flight',NULL,'open',1,'rule:hazard-abff84d3b92d45e30851a3b3.entered','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','2026-11-16T09:20:00.000000Z');
INSERT INTO "incident_transitions" VALUES(4,'inc-smoke-sent',NULL,'open',1,'rule:hazard-8bfe23328362f971040f05e8.entered','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','2026-11-16T09:30:00.000000Z');
INSERT INTO "incident_transitions" VALUES(5,'inc-smoke-dead',NULL,'open',1,'rule:hazard-785b7c39e38a1e34bf0e0d89.entered','2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this is a candidate, not a fire alarm','2026-11-16T09:40:00.000000Z');
INSERT INTO "incident_transitions" VALUES(6,'inc-door-queued',NULL,'open',1,'rule:zone-door-1.entered','confirmed track 1 in restricted zone ''door'' for 1.0 s (threshold 1 s); identity not considered','2026-11-16T09:50:00.000000Z');
INSERT INTO "incident_transitions" VALUES(7,'inc-yard-sent',NULL,'open',1,'rule:zone-yard-1.entered','confirmed track 1 in restricted zone ''yard'' for 1.0 s (threshold 1 s); identity not considered','2026-11-16T09:50:05.000000Z');
CREATE TABLE incidents (
        incident_id TEXT PRIMARY KEY,
        camera_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        zone_id TEXT,
        correlation_key TEXT NOT NULL,
        rule_revision TEXT NOT NULL,
        severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
        status TEXT NOT NULL CHECK (status IN ('candidate', 'open', 'acknowledged', 'resolved', 'dismissed')),
        revision INTEGER NOT NULL CHECK (revision >= 1),
        title TEXT NOT NULL,
        linked_incident_id TEXT REFERENCES incidents (incident_id),
        first_observed_utc TEXT NOT NULL,
        last_observed_utc TEXT NOT NULL,
        last_boot_id TEXT NOT NULL,
        last_mono_ns INTEGER NOT NULL,
        created_utc TEXT NOT NULL,
        updated_utc TEXT NOT NULL
    );
INSERT INTO "incidents" VALUES('inc-smoke-queued','cam-1','scene.fire_smoke_candidate',NULL,'cam-1|scene.fire_smoke_candidate|-','hazard-vlm-only-1','warning','open',1,'Possible fire or smoke (scene model only, unconfirmed)',NULL,'2026-11-16T09:00:00.000000Z','2026-11-16T09:00:00.000000Z','boot-beta1',1000000000,'2026-11-16T09:00:00.000000Z','2026-11-16T09:00:00.000000Z');
INSERT INTO "incidents" VALUES('inc-smoke-retrying','cam-1','scene.fire_smoke_candidate',NULL,'cam-1|scene.fire_smoke_candidate|-','hazard-vlm-only-1','warning','open',1,'Possible fire or smoke (scene model only, unconfirmed)','inc-smoke-queued','2026-11-16T09:10:00.000000Z','2026-11-16T09:10:00.000000Z','boot-beta1',601000000000,'2026-11-16T09:10:00.000000Z','2026-11-16T09:10:00.000000Z');
INSERT INTO "incidents" VALUES('inc-smoke-in-flight','cam-1','scene.fire_smoke_candidate',NULL,'cam-1|scene.fire_smoke_candidate|-','hazard-vlm-only-1','warning','open',1,'Possible fire or smoke (scene model only, unconfirmed)','inc-smoke-retrying','2026-11-16T09:20:00.000000Z','2026-11-16T09:20:00.000000Z','boot-beta1',1201000000000,'2026-11-16T09:20:00.000000Z','2026-11-16T09:20:00.000000Z');
INSERT INTO "incidents" VALUES('inc-smoke-sent','cam-1','scene.fire_smoke_candidate',NULL,'cam-1|scene.fire_smoke_candidate|-','hazard-vlm-only-1','warning','open',1,'Possible fire or smoke (scene model only, unconfirmed)','inc-smoke-in-flight','2026-11-16T09:30:00.000000Z','2026-11-16T09:30:00.000000Z','boot-beta1',1801000000000,'2026-11-16T09:30:00.000000Z','2026-11-16T09:30:00.000000Z');
INSERT INTO "incidents" VALUES('inc-smoke-dead','cam-1','scene.fire_smoke_candidate',NULL,'cam-1|scene.fire_smoke_candidate|-','hazard-vlm-only-1','warning','open',1,'Possible fire or smoke (scene model only, unconfirmed)','inc-smoke-sent','2026-11-16T09:40:00.000000Z','2026-11-16T09:40:00.000000Z','boot-beta1',2401000000000,'2026-11-16T09:40:00.000000Z','2026-11-16T09:40:00.000000Z');
INSERT INTO "incidents" VALUES('inc-door-queued','cam-1','zone.restricted_entry','door','cam-1|zone.restricted_entry|door','rev-a','warning','open',1,'Person in restricted zone ''door''',NULL,'2026-11-16T09:50:00.000000Z','2026-11-16T09:50:00.000000Z','boot-beta1',3001000000000,'2026-11-16T09:50:00.000000Z','2026-11-16T09:50:00.000000Z');
INSERT INTO "incidents" VALUES('inc-yard-sent','cam-1','zone.restricted_entry','yard','cam-1|zone.restricted_entry|yard','rev-a','warning','open',2,'Person in restricted zone ''yard''',NULL,'2026-11-16T09:50:05.000000Z','2026-11-16T09:50:05.000000Z','boot-beta1',3006000000000,'2026-11-16T09:50:05.000000Z','2026-11-16T09:50:25.000000Z');
CREATE TABLE observations (
        observation_id TEXT PRIMARY KEY,
        incident_id TEXT REFERENCES incidents (incident_id),
        outcome TEXT NOT NULL,
        recorded_utc TEXT NOT NULL
    );
INSERT INTO "observations" VALUES('hazard-0b54c33bcaa7c04f64fe98c9.entered','inc-smoke-queued','created','2026-11-16T09:00:00.000000Z');
INSERT INTO "observations" VALUES('hazard-fb2ef2ce1fac5b6adc6b6f18.entered','inc-smoke-retrying','created','2026-11-16T09:10:00.000000Z');
INSERT INTO "observations" VALUES('hazard-abff84d3b92d45e30851a3b3.entered','inc-smoke-in-flight','created','2026-11-16T09:20:00.000000Z');
INSERT INTO "observations" VALUES('hazard-8bfe23328362f971040f05e8.entered','inc-smoke-sent','created','2026-11-16T09:30:00.000000Z');
INSERT INTO "observations" VALUES('hazard-785b7c39e38a1e34bf0e0d89.entered','inc-smoke-dead','created','2026-11-16T09:40:00.000000Z');
INSERT INTO "observations" VALUES('zone-door-1.entered','inc-door-queued','created','2026-11-16T09:50:00.000000Z');
INSERT INTO "observations" VALUES('zone-yard-1.entered','inc-yard-sent','created','2026-11-16T09:50:05.000000Z');
INSERT INTO "observations" VALUES('zone-yard-1.ended','inc-yard-sent','ended_noted','2026-11-16T09:50:25.000000Z');
CREATE TABLE outbox (
        outbox_id INTEGER PRIMARY KEY,
        incident_id TEXT NOT NULL REFERENCES incidents (incident_id),
        channel TEXT NOT NULL,
        policy_revision TEXT NOT NULL,
        message_kind TEXT NOT NULL,
        priority INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'leased', 'sent', 'dead')),
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_utc TEXT NOT NULL,
        lease_owner TEXT,
        lease_expires_utc TEXT,
        last_error TEXT,
        ambiguous INTEGER NOT NULL DEFAULT 0,
        provider_message_id TEXT,
        budget_start_utc TEXT NOT NULL,
        created_utc TEXT NOT NULL,
        updated_utc TEXT NOT NULL,
        UNIQUE (incident_id, channel, policy_revision, message_kind)
    );
INSERT INTO "outbox" VALUES(1,'inc-smoke-queued','telegram','5e8c95aed424','opened',1,'pending',0,'2026-11-16T09:00:00.000000Z',NULL,NULL,NULL,0,NULL,'2026-11-16T09:00:00.000000Z','2026-11-16T09:00:00.000000Z','2026-11-16T09:00:00.000000Z');
INSERT INTO "outbox" VALUES(2,'inc-smoke-retrying','telegram','5e8c95aed424','opened',1,'pending',1,'2026-11-16T09:50:27.835911Z',NULL,NULL,'HTTP 502',0,NULL,'2026-11-16T09:10:00.000000Z','2026-11-16T09:10:00.000000Z','2026-11-16T09:50:25.000000Z');
INSERT INTO "outbox" VALUES(3,'inc-smoke-in-flight','telegram','5e8c95aed424','opened',1,'leased',1,'2026-11-16T09:20:00.000000Z','worker-died','2026-11-16T09:51:25.000000Z',NULL,0,NULL,'2026-11-16T09:20:00.000000Z','2026-11-16T09:20:00.000000Z','2026-11-16T09:50:25.000000Z');
INSERT INTO "outbox" VALUES(4,'inc-smoke-sent','telegram','5e8c95aed424','opened',1,'sent',1,'2026-11-16T09:30:00.000000Z',NULL,NULL,NULL,0,'synthetic-1','2026-11-16T09:30:00.000000Z','2026-11-16T09:30:00.000000Z','2026-11-16T09:50:25.000000Z');
INSERT INTO "outbox" VALUES(5,'inc-smoke-dead','telegram','5e8c95aed424','opened',1,'dead',1,'2026-11-16T09:40:00.000000Z',NULL,NULL,'needs operator action: HTTP 401, error 401: Unauthorized',0,NULL,'2026-11-16T09:40:00.000000Z','2026-11-16T09:40:00.000000Z','2026-11-16T09:50:25.000000Z');
INSERT INTO "outbox" VALUES(6,'inc-door-queued','telegram','5e8c95aed424','opened',1,'pending',0,'2026-11-16T09:50:00.000000Z',NULL,NULL,NULL,0,NULL,'2026-11-16T09:50:00.000000Z','2026-11-16T09:50:00.000000Z','2026-11-16T09:50:00.000000Z');
INSERT INTO "outbox" VALUES(7,'inc-yard-sent','telegram','5e8c95aed424','opened',1,'sent',1,'2026-11-16T09:50:05.000000Z',NULL,NULL,NULL,0,'synthetic-1','2026-11-16T09:50:05.000000Z','2026-11-16T09:50:05.000000Z','2026-11-16T09:50:25.000000Z');
CREATE INDEX incidents_camera_time ON incidents (camera_id, first_observed_utc);
CREATE INDEX incidents_status_time ON incidents (status, updated_utc);
CREATE INDEX incidents_correlation ON incidents (correlation_key, status);
CREATE INDEX evidence_incident ON incident_evidence (incident_id, evidence_seq);
CREATE INDEX evidence_episode ON incident_evidence (episode_id);
CREATE INDEX transitions_incident ON incident_transitions (incident_id, transition_seq);
CREATE INDEX outbox_due ON outbox (status, next_attempt_utc, priority);
CREATE INDEX attempts_outbox ON delivery_attempts (outbox_id, attempt_seq);
CREATE INDEX annotations_incident ON incident_annotations (incident_id, annotation_seq);
CREATE INDEX snapshots_retention ON incident_snapshots (state, recorded_utc);
COMMIT;
PRAGMA user_version = 3;
