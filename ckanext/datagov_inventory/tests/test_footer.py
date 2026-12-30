"""Tests for the GSA Identifier footer."""

import re

import pytest

import ckan.tests.factories as factories
from ckan.lib.helpers import url_for

REQUIRED_LINKS = [
    ('About GSA', 'https://www.gsa.gov/about-gsa'),
    (
        'Accessibility statement',
        'https://www.gsa.gov/website-information/accessibility-statement',
    ),
    (
        'FOIA requests',
        'https://www.gsa.gov/reference/freedom-of-information-act-foia',
    ),
    (
        'No FEAR Act data',
        'https://www.gsa.gov/reference/civil-rights-programs/the-no-fear-act',
    ),
    ('Office of the Inspector General', 'https://www.gsaig.gov'),
    (
        'Performance reports',
        'https://www.gsa.gov/about-gsa/newsroom/budget-and-performance',
    ),
    (
        'Privacy policy',
        'https://www.gsa.gov/website-information/website-policies#privacy',
    ),
]


def _footer(html):
    match = re.search(r'<footer\b.*?</footer>', html, re.S)
    assert match, 'page has no footer'
    return match.group(0)


def _text(markup):
    return ' '.join(re.sub(r'<[^>]+>', ' ', markup).split())


@pytest.mark.ckan_config('ckan.plugins', 'datagov_inventory')
@pytest.mark.usefixtures('with_plugins', 'clean_db')
class TestFooter:
    def _footers(self, app):
        return self._signed_in_footer(app), self._anonymous_footer(app)

    def _signed_in_footer(self, app):
        user = factories.User()
        response = app.get(
            url_for('user.read', id=user['name']),
            extra_environ={'REMOTE_USER': user['name']},
            status=200,
        )
        return _footer(response.data.decode('utf-8'))

    def _anonymous_footer(self, app):
        response = app.get('/no-such-page', status=404)
        return _footer(response.data.decode('utf-8'))

    def test_shows_seal_domain_and_powered_by_wording(self, app):
        for footer in self._footers(app):
            text = _text(footer)
            domain = re.search(
                r'<p class="usa-identifier__identity-domain">(.*?)</p>',
                footer,
                re.S,
            )
            assert domain
            assert _text(domain.group(1)) == 'inventory.data.gov'
            assert (
                'Powered by the U.S. General Services Administration' in text
            )
            assert re.search(
                r'<img[^>]+src="/gsa-seal-white\.svg"[^>]+alt="GSA seal"',
                footer,
            )

    def test_omits_old_gsa_wording_tts_and_ckan_footer(self, app):
        for footer in self._footers(app):
            text = _text(footer)
            assert not re.search(
                r'An official website of the (U\.S\. )?General Services',
                text,
                re.I,
            )
            assert 'Technology Transformation Services' not in text
            assert 'CKAN' not in text

    def test_lists_required_links_in_order(self, app):
        footer = self._signed_in_footer(app)
        nav = re.search(
            r'<nav\b[^>]*aria-label="Important links".*?</nav>', footer, re.S
        )
        assert nav, 'footer has no Important links nav'
        links = re.findall(
            r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', nav.group(0), re.S
        )
        found = [(_text(label), href) for href, label in links]
        assert found == REQUIRED_LINKS

    def test_links_to_usa_gov(self, app):
        footer = self._signed_in_footer(app)
        assert (
            'Looking for U.S. government information and services?'
            in _text(footer)
        )
        assert re.search(
            r'<a\b[^>]*href="https://www\.usa\.gov/"[^>]*>\s*Visit USA\.gov',
            footer,
        )

    def test_serves_seal_as_svg(self, app):
        response = app.get('/gsa-seal-white.svg', status=200)
        assert 'image/svg+xml' in response.headers['Content-Type']
