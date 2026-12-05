-- The Modrinth App's app.db, schema only: the tables youpdated-scanning reads
-- Captured with `SELECT sql FROM sqlite_master`

CREATE TABLE instances (
	id TEXT NOT NULL,
	path TEXT NOT NULL,
	applied_content_set_id TEXT NULL,

	install_stage TEXT NOT NULL,
	launcher_feature_version TEXT NOT NULL,
	update_channel TEXT NOT NULL DEFAULT 'release',

	name TEXT NOT NULL,
	icon_path TEXT NULL,

	created INTEGER NOT NULL,
	modified INTEGER NOT NULL,
	last_played INTEGER NULL,

	submitted_time_played INTEGER NOT NULL DEFAULT 0,
	recent_time_played INTEGER NOT NULL DEFAULT 0,

	PRIMARY KEY (id),
	UNIQUE (path)
);

CREATE INDEX instances_applied_content_set_id
	ON instances(applied_content_set_id);

CREATE INDEX instances_path ON instances(path);

CREATE TABLE instance_links (
	instance_id TEXT NOT NULL,
	link_kind TEXT NOT NULL,

	modrinth_project_id TEXT NULL,
	modrinth_version_id TEXT NULL,

	server_project_id TEXT NULL,

	content_project_id TEXT NULL,
	content_version_id TEXT NULL,

	hosting_server_id TEXT NULL,
	hosting_instance_ids JSONB NULL,
	hosting_active_instance_id TEXT NULL,

	shared_instance_id TEXT NULL, imported_name TEXT NULL, imported_version_number TEXT NULL, imported_filename TEXT NULL, shared_instance_role TEXT NULL, shared_instance_manager_id TEXT NULL, shared_instance_linked_user_id TEXT NULL, shared_instance_server_manager_name TEXT NULL, shared_instance_server_manager_icon_url TEXT NULL, shared_instance_restored_from_remote INTEGER NOT NULL DEFAULT 0,

	PRIMARY KEY (instance_id),
	FOREIGN KEY (instance_id) REFERENCES instances(id) ON DELETE CASCADE
);

CREATE INDEX instance_links_hosting_active_instance_id
	ON instance_links(hosting_active_instance_id);

CREATE INDEX instance_links_hosting_server_id
	ON instance_links(hosting_server_id);

CREATE INDEX instance_links_link_kind ON instance_links(link_kind);

CREATE INDEX instance_links_modrinth_project_id
	ON instance_links(modrinth_project_id);

CREATE INDEX instance_links_server_project_id
	ON instance_links(server_project_id);

CREATE INDEX instance_links_shared_instance_id
	ON instance_links(shared_instance_id);

CREATE TABLE instance_content_sets (
	id TEXT NOT NULL,
	instance_id TEXT NOT NULL,

	name TEXT NOT NULL,
	source_kind TEXT NOT NULL,
	status TEXT NOT NULL,

	game_version TEXT NOT NULL,
	protocol_version INTEGER NULL,
	loader TEXT NOT NULL,
	loader_version TEXT NULL,

	created INTEGER NOT NULL,
	modified INTEGER NOT NULL,

	PRIMARY KEY (id),
	FOREIGN KEY (instance_id) REFERENCES instances(id) ON DELETE CASCADE
);

CREATE INDEX instance_content_sets_instance_id
	ON instance_content_sets(instance_id);

CREATE TABLE instance_content_entries (
	id TEXT NOT NULL,
	instance_id TEXT NOT NULL,
	content_set_id TEXT NOT NULL,
	file_id TEXT NULL,

	project_type TEXT NOT NULL,
	project_id TEXT NULL,
	version_id TEXT NULL,

	source_kind TEXT NOT NULL,
	server_requirement TEXT NOT NULL,
	client_requirement TEXT NOT NULL,
	enabled INTEGER NOT NULL DEFAULT 1,

	added_at INTEGER NOT NULL,
	modified_at INTEGER NOT NULL,

	PRIMARY KEY (id),
	FOREIGN KEY (instance_id) REFERENCES instances(id) ON DELETE CASCADE,
	FOREIGN KEY (content_set_id)
		REFERENCES instance_content_sets(id)
		ON DELETE CASCADE,
	FOREIGN KEY (file_id) REFERENCES instance_files(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX instance_content_entries_content_set_file_unique
	ON instance_content_entries(content_set_id, file_id)
	WHERE file_id IS NOT NULL;

CREATE INDEX instance_content_entries_content_set_id
	ON instance_content_entries(content_set_id);

CREATE UNIQUE INDEX instance_content_entries_content_set_project_version_unique
	ON instance_content_entries(content_set_id, project_id, version_id)
	WHERE file_id IS NULL
		AND project_id IS NOT NULL
		AND version_id IS NOT NULL;

CREATE INDEX instance_content_entries_file_id
	ON instance_content_entries(file_id);

CREATE INDEX instance_content_entries_instance_id
	ON instance_content_entries(instance_id);

CREATE INDEX instance_content_entries_project_id
	ON instance_content_entries(project_id);

CREATE INDEX instance_content_entries_source_kind
	ON instance_content_entries(source_kind);

CREATE INDEX instance_content_entries_version_id
	ON instance_content_entries(version_id);

CREATE TABLE cache (
    id TEXT NOT NULL,
    data_type TEXT NOT NULL,
    alias TEXT NULL,

    data JSONB NULL,
    expires INTEGER NOT NULL,

    UNIQUE (data_type, alias),
    PRIMARY KEY (id, data_type)
);

CREATE INDEX cache_expires ON cache (expires);
