import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ProxyConfigurationTestCase(unittest.TestCase):
    def test_tls_and_two_layer_limits_are_configured(self):
        config = (ROOT / "deploy/nginx/default.conf.template").read_text(encoding="utf-8")
        for directive in (
            "ssl_protocols TLSv1.2 TLSv1.3;",
            "zone=global_per_ip:10m rate=30r/s;",
            "zone=auth_per_ip:10m rate=5r/m;",
            "limit_conn connections_per_ip 20;",
            "limit_req zone=global_per_ip burst=60 nodelay;",
            "limit_req zone=auth_per_ip burst=5 nodelay;",
            "limit_req_status 429;",
            'proxy_set_header X-Forwarded-Proto https;',
            'proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;',
            "${HSTS_HEADER}",
        ):
            self.assertIn(directive, config)
        self.assertEqual(config.count("proxy_set_header X-Forwarded-Proto https;"), 2)
        self.assertEqual(config.count("{"), config.count("}"))
        self.assertLess(config.index("map $request_method $auth_limit_key"), config.index("limit_req_zone $auth_limit_key"))
        for variable in ("WEB_UPSTREAM", "SERVER_NAME", "HTTPS_PORT_SUFFIX", "CERT_DIR", "HSTS_HEADER"):
            self.assertIn("${" + variable + "}", config)

    def test_compose_exposes_only_proxy_and_trusts_one_proxy(self):
        compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        self.assertIn('TRUST_PROXY: "1"', compose)
        self.assertIn("image: nginx:1.27-alpine", compose)
        self.assertIn("RATELIMIT_STORAGE_URI: redis://redis:6379/1", compose)
        self.assertIn("./.certs:/etc/nginx/certs:ro", compose)
        self.assertIn('"${BIND_ADDRESS:-127.0.0.1}:${HTTPS_PORT:-8443}:8443"', compose)
        web_section = compose.split("  web:\n", 1)[1].split("  proxy:\n", 1)[0]
        self.assertIn('expose:\n      - "7100"', web_section)
        self.assertNotIn("ports:", web_section)


if __name__ == "__main__":
    unittest.main()
