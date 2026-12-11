<?php
// Refresh Moodle's language discovery after installing or replacing its image.
define('CLI_SCRIPT', true);
require('/var/www/html/config.php');

get_string_manager()->reset_caches();
