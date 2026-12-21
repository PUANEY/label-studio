
import { ImageView, LabelStudio, Sidebar } from "@humansignal/frontend-test/helpers/LSF";

const config = `
  <View>
    <Image name="image" value="$image" />
    <PolygonLabels name="region" toName="image">
      <Label value="water" />
    </PolygonLabels>
  </View>
`;
const image = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII=";

describe("MZS inference polygon result round-trip through the real Label Studio editor", () => {
  it("loads inference points into PolygonRegion and serializes the same coordinate pairs", () => {
    cy.task("inferencePolygon").then((result) => {
      expect(result.type).to.equal("polygonlabels");
      expect(result.value.points).to.be.an("array").and.not.empty;
      expect(result.value.polygonlabels).to.deep.equal(["water"]);

      LabelStudio.params()
        .config(config)
        .data({ image })
        .withResult([result])
        .init();

      LabelStudio.waitForObjectsReady();
      ImageView.waitForImage();
      Sidebar.hasRegions(1);
      LabelStudio.serialize().then((serialized) => {
        const polygon = serialized.find((entry) => entry.type === "polygonlabels");
        expect(polygon, "serialized polygon result").to.exist;
        expect(polygon.value.points).to.deep.equal(result.value.points);
        expect(polygon.value.polygonlabels).to.deep.equal(["water"]);
      });
    });
  });
});
