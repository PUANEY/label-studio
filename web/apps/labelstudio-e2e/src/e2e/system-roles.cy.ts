describe("System Roles permissions drawer", () => {
  const drawer = '[role="dialog"].mzs-ant-drawer-content';
  const search = '[data-testid="mzs-role-search"]';
  const assign = '[data-testid="mzs-role-assign-manager"]';

  it("releases the roles page for pointer input after closing or saving permissions", () => {
    cy.viewport(1440, 900);
    cy.visit("system/roles?mzs_api=mock&mzs_scenario=default");
    cy.get('[data-testid="mzs-roles-table"]').should("be.visible");

    for (const action of ["cancel", "close", "save"]) {
      cy.get(assign).click();
      cy.get(drawer).should("be.visible");
      cy.get(drawer).find('input[type="checkbox"]').first().click();

      if (action === "cancel") cy.get(drawer).find(".mzs-ant-drawer-footer button").first().click();
      if (action === "close") cy.get(drawer).find(".mzs-ant-drawer-close").click();
      if (action === "save") cy.get('[data-testid="mzs-perm-save"]').click();

      cy.get(drawer).should("not.be.visible");
      if (action === "save") {
        const notice = ".mzs-ant-notification-notice-wrapper";
        cy.get(notice).should("be.visible");
        cy.get('[data-testid="mzs-role-create"]').click({ timeout: 1200 });
        cy.get('[data-testid="mzs-role-modal"]').should("be.visible");
        cy.get(notice).should("be.visible");
        cy.get(".mzs-ant-modal-close").click();
      }
      cy.get(search).click().should("be.focused");
    }

    cy.get('[data-testid="mzs-role-edit-manager"]').click();
    cy.get('[data-testid="mzs-role-modal"]').should("be.visible");
  });
});
