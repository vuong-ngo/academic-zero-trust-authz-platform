<?php
unset($CFG);
global $CFG;
$CFG = new stdClass();
// Compose supplies connection settings. Keep credentials out of the image.
$CFG->dbtype = 'pgsql';
$CFG->dblibrary = 'native';
$CFG->dbhost = 'db';
$CFG->dbname = getenv('POSTGRES_DB');
$CFG->dbuser = getenv('POSTGRES_USER');
$CFG->dbpass = getenv('POSTGRES_PASSWORD');
$CFG->prefix = 'mdl_';
$CFG->dboptions = ['dbpersist' => false, 'dbport' => 5432];
// The gateway preserves this public URL and the browser Host header.
$CFG->wwwroot = getenv('MOODLE_URL');
// Uploaded files and caches live outside Apache's document root.
$CFG->dataroot = '/var/www/moodledata';
$CFG->admin = 'admin';
$CFG->directorypermissions = 02770;
$CFG->routerconfigured = false;
$CFG->forcelogin = true;
$CFG->debugdisplay = false;
// English is the default. Users can switch to the Vietnamese pack in the image.
$CFG->lang = 'en';
$CFG->autolang = false;
$CFG->langmenu = true;
$CFG->langlist = 'en,vi';
$CFG->langotherroot = '/opt/moodle-lang';
$CFG->langautoupdate = false;
require_once(__DIR__ . '/lib/setup.php');
