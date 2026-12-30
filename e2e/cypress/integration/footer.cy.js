describe('Footer', () => {
    const assertFooter = () => {
        cy.get('footer').within(() => {
            cy.contains('Powered by the U.S. General Services Administration');
            cy.contains('inventory.data.gov');
            cy.get('img[alt="GSA seal"]').should('be.visible');
            cy.get('nav[aria-label="Important links"] a').should('have.length', 7);
            cy.contains('a', 'Visit USA.gov').should('have.attr', 'href', 'https://www.usa.gov/');
        });
    };

    it('Shows the GSA footer to anonymous users on the error page', () => {
        cy.logout();
        cy.visit('/dataset', { failOnStatusCode: false });
        assertFooter();
    });

    it('Shows the GSA footer to logged in users', () => {
        cy.login();
        cy.visit('/dataset');
        assertFooter();
        cy.visit('/no-such-page', { failOnStatusCode: false });
        assertFooter();
        cy.get('footer').should('not.contain', 'CKAN');
    });

    it('Serves the GSA seal from the app origin', () => {
        cy.request('/gsa-seal-white.svg').then((response) => {
            expect(response.status).to.eq(200);
            expect(response.headers['content-type']).to.include('image/svg+xml');
        });
    });

    [320, 375, 1440].forEach((width) => {
        it(`Does not scroll sideways at ${width}px`, () => {
            cy.viewport(width, 800);
            cy.login();
            cy.visit('/dataset');
            cy.get('footer').should('be.visible');
            cy.document().then((doc) => {
                expect(doc.documentElement.scrollWidth).to.be.at.most(doc.documentElement.clientWidth);
            });
        });
    });

    [375, 1440].forEach((width) => {
        it(`Ends at the bottom of a short page at ${width}px`, () => {
            cy.viewport(width, 1400);
            cy.logout();
            cy.visit('/no-such-page', { failOnStatusCode: false });
            cy.get('footer').should('be.visible').then(($footer) => {
                const gap = Cypress.$(cy.state('window')).height() - $footer[0].getBoundingClientRect().bottom;
                expect(Math.abs(gap)).to.be.at.most(1);
            });
        });
    });
});
