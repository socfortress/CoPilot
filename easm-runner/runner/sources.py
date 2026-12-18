"""subfinder's passive sources the runner may use, by their terms (checked for v2.17.0).

subfinder's default set includes sources whose terms forbid commercial use, and sources
that are gone, so the runner always passes its own list with ``-s``. Of the 17 sources
that work without a key:

- **On by default**: crt.sh (Sectigo publishes no terms; its author's only limits are
  slow queries killed, abusers blocked, no uptime promise), ScanMalware (its terms allow
  results to protect you, your organisation or your customers; credit it where results
  are published, and no bulk resale) and Common Crawl (its terms allow commercial use;
  run slowly).
- **Opt-in** (they publish no terms; ideally enabled after the operator's written OK):
  RapidDNS, Anubis, THC, crt.name.
- **Never**: subdomaincenter (personal, non-commercial use only), waybackarchive
  (scholarship and research only), shodanct (no automated access or resale without an
  agreement), hackertarget (no third-party use), hudsonrock (no licence; infostealer
  data), and digitorus, threatcrowd, submd, reconeer and sitedossier (gone, blocked, or
  removed from subfinder after v2.17.0).

Certificate Transparency itself has no terms against commercial use; reading CT logs
directly is the long-term alternative to crt.sh.
"""

DEFAULT_SOURCES = ("crtsh", "scanmalware", "commoncrawl")
OPT_IN_SOURCES = ("rapiddns", "anubis", "thc", "crtname")
ALLOWED_SOURCES = DEFAULT_SOURCES + OPT_IN_SOURCES

# Requests per source, within each operator's published or reported limits (subfinder's
# ``-rls``): crt.sh 5 a minute per address; Common Crawl's index is heavily rate-limited;
# RapidDNS 30 a minute; Anubis 60 per 10 seconds; THC half a request a second; crt.name 100
# a day per address.
RATE_LIMITS = ("crtsh=5/m", "scanmalware=10/m", "commoncrawl=10/m", "rapiddns=30/m", "anubis=60/m", "thc=30/m", "crtname=1/m")
