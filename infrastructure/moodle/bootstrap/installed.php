<?php
// Inspect the database before Moodle's own bootstrap can run.
foreach (['PGDATABASE' => 'POSTGRES_DB', 'PGUSER' => 'POSTGRES_USER', 'PGPASSWORD' => 'POSTGRES_PASSWORD'] as $pg => $source) {
    putenv($pg . '=' . getenv($source));
}
$connection = @pg_connect('host=db port=5432 connect_timeout=5');
putenv('PGPASSWORD');
if (!$connection) {
    fwrite(STDERR, "Could not connect to PostgreSQL. Check the lab database credentials.\n");
    exit(1);
}

function database_value($connection, string $sql): ?string {
    $result = pg_query($connection, $sql);
    if (!$result) {
        throw new RuntimeException('Failed to inspect Moodle database.');
    }
    $row = pg_fetch_row($result);
    return $row === false ? null : $row[0];
}

$config = database_value($connection, "SELECT to_regclass('public.mdl_config')");
if ($config === null) {
    $tables = database_value($connection,
        "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND left(tablename, 4) = 'mdl_'");
    if ((int)$tables > 0) {
        throw new RuntimeException('Partial Moodle tables exist. Inspect database before retrying.');
    }
    exit(2);
}
$storedversion = database_value($connection, "SELECT value FROM mdl_config WHERE name = 'version'");
if (!is_numeric($storedversion)) {
    throw new RuntimeException('Partial installation. Inspect database before retrying.');
}

// Version metadata refers to Moodle constants that are unavailable before bootstrap.
$metadata = file_get_contents('/var/www/html/version.php');
if ($metadata === false || !preg_match('/^\s*\$version\s*=\s*(\d+(?:\.\d+)?)\s*;/m', $metadata, $match)) {
    throw new RuntimeException('Could not read the Moodle code version.');
}
if ((float)$storedversion !== (float)$match[1]) {
    throw new RuntimeException('Moodle code/database versions differ. An explicit upgrade is required.');
}
exit(0);
