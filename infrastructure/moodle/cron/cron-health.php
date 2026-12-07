<?php
// The worker normally writes this once a minute, after a successful Moodle run.
$lastsuccess = @filemtime('/tmp/k6-cron-last-success');
if ($lastsuccess === false || time() - $lastsuccess > 180) {
    fwrite(STDERR, "Moodle cron has no successful run in the past three minutes.\n");
    exit(1);
}
