import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import configure from "../../web/libs/frontend-test/src/configure";

const serviceDir = path.dirname(fileURLToPath(import.meta.url));
const editorDir = path.resolve(serviceDir, "../../web/libs/editor");
const python = path.join(serviceDir, ".venv/bin/python");
const serviceScript = String.raw`
import json, sys
from pathlib import Path
sys.path.insert(0, 'tests')
from helpers import BLUE, png, predict_body, call
from mzs_inference.config import Config
from mzs_inference.http import create_app
token = 'editor-roundtrip-test-token-' + 'x' * 40
app = create_app(Config(auth_token=token, models_dir=Path('models'), device='cpu'))
app.ensure_started()
try:
 body = predict_body('synth-seg', [png(BLUE)], label_map={'blue':'water','green':'vegetation','red':'vehicle'}, schema={'config_digest':'editor-roundtrip-v1','output_controls':[{'from_name':'region','to_name':'image','type':'PolygonLabels','labels':['water','vegetation','vehicle']}]})
 response = call(app, 'POST', '/v1/predict', body=json.dumps(body).encode(), token=token)
 assert response.status == 200, response.json
 print(json.dumps(response.json['items'][0]['result'][0]))
finally:
 app._stop()
`;

export default configure(
  (config) => ({
    ...config,
    e2e: {
      ...config.e2e,
      specPattern: path.join(serviceDir, "tests/label_studio_polygon_roundtrip.cy.ts"),
      tsConfig: path.join(editorDir, "tsconfig.json"),
    },
  }),
  (on) => {
    on("task", {
      inferencePolygon() {
        const output = execFileSync(python, ["-c", serviceScript], {
          cwd: serviceDir,
          env: { ...process.env, PYTHONPATH: "src" },
          encoding: "utf8",
        });
        return JSON.parse(output);
      },
    });
  },
  { rootDir: editorDir },
);
