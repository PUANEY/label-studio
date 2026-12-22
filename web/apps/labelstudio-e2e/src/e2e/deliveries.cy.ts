describe("Delivery Center table layout", () => {
  const table = '[data-testid="mzs-deliveries-table"]';
  const firstThree = ["DL-032", "DL-031", "DL-030"];

  function visitDeliveries(width: number) {
    cy.viewport(width, 900);
    cy.visit("deliveries?mzs_api=mock&mzs_scenario=default");
    cy.get(table).should("be.visible");
  }

  function checkManifestTargets() {
    for (const number of firstThree) {
      cy.get(`${table} [data-testid="mzs-delivery-manifest-${number}"]`)
        .scrollIntoView()
        .should(($button) => {
          const button = $button[0];
          const { left, top, width, height } = button.getBoundingClientRect();
          const target = button.ownerDocument.elementFromPoint(left + width / 2, top + height / 2);
          expect(target?.closest("button")?.dataset.testid, `manifest hit target for ${number}`).to.equal(
            button.dataset.testid,
          );
        });
    }
  }

  it("keeps the first three manifest hit targets in their own rows", () => {
    visitDeliveries(1440);
    checkManifestTargets();
  });

  for (const width of [1024, 1280]) {
    it(`keeps horizontal scrolling inside the table at ${width}px`, () => {
      visitDeliveries(width);
      cy.document().should(({ documentElement }) => {
        expect(documentElement.scrollWidth).to.equal(documentElement.clientWidth);
      });
      cy.get(table).should(($table) => {
        expect($table[0].scrollWidth).to.be.greaterThan($table[0].clientWidth);
      });
      checkManifestTargets();
      cy.get(table).should(($table) => {
        expect($table[0].scrollLeft).to.be.greaterThan(0);
      });
      cy.window().its("scrollX").should("equal", 0);
    });
  }
});
