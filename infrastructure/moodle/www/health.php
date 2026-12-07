<?php
// Check a real login form, not an HTTP redirect or an error page.
$url = rtrim(getenv('MOODLE_URL'), '/');
$parts = parse_url($url);
if (!$parts || $parts['scheme'] !== 'http' || !empty($parts['path'])) {
    fwrite(STDERR, "Lab requires an HTTP root URL.\n"); exit(1);
}
$port = $parts['port'] ?? 80;
$ch = curl_init($url . '/login/index.php');
curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 10,
    CURLOPT_PROXY => '', CURLOPT_FOLLOWLOCATION => false,
    CURLOPT_CONNECT_TO => [$parts['host'] . ':' . $port . ':127.0.0.1:80']]);
$body = curl_exec($ch);
$status = curl_getinfo($ch, CURLINFO_HTTP_CODE);
if ($body === false || $status !== 200 || strpos($body, 'name="logintoken"') === false) {
    fwrite(STDERR, "Moodle login healthcheck failed (HTTP $status).\n"); exit(1);
}
echo "PASS: Moodle login form responds.\n";
