import { useCallback, useState } from "react";
import { Button } from "@humansignal/ui";
import { useAPI } from "../../../providers/ApiProvider";
import { Typography } from "@humansignal/ui";
import { useSettingsCopy } from "../settingsCopy";

export const TestRequest = ({ backend }) => {
  const copy = useSettingsCopy();
  const api = useAPI();
  const [testResponse, setTestResponse] = useState({});
  console.log(testResponse.url);

  const sendTestRequest = useCallback(
    async (backend) => {
      const response = await api.callApi("predictWithML", {
        params: {
          pk: backend.id,
          random: true,
        },
      });

      if (response) setTestResponse(response);
    },
    [setTestResponse],
  );

  return (
    <section>
      <Button
        onClick={() => {
          sendTestRequest(backend);
        }}
      >
        {copy("Send Request", "发送请求")}
      </Button>
      <Typography size="smaller" className="my-tight">
        {copy(
          "This sends a test request to the prediction endpoint of the ML Backend using a random task.",
          "使用随机任务向机器学习后端的预测端点发送测试请求。",
        )}
      </Typography>
      <div className="grid grid-cols-2 gap-base">
        <div className="flex flex-col gap-tighter">
          <Typography variant="title" size="medium">
            {copy("Request", "请求")}{" "}
          </Typography>
          <div className="bg-neutral-surface rounded-md p-tight overflow-y-scroll max-h-[400px] min-h-[90px]">
            <pre className="whitespace-pre-wrap break-words text-body-small">
              {testResponse.url && `POST ${testResponse.url}\n\n${JSON.stringify(testResponse.request, null, 2)}`}
            </pre>
          </div>
        </div>
        <div className="flex flex-col gap-tighter">
          <Typography variant="title" size="medium">
            {copy("Response", "响应")}
          </Typography>
          <div className="bg-neutral-surface rounded-md p-tight overflow-y-scroll max-h-[400px] min-h-[90px]">
            <pre className="whitespace-pre-wrap break-words text-body-small">
              {testResponse.status && `${testResponse.status}\n\n${JSON.stringify(testResponse.response, null, 2)}`}
            </pre>
          </div>
        </div>
      </div>
    </section>
  );
};
