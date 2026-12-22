import { useCallback, useState } from "react";
import { Button } from "@humansignal/ui";
import { useAPI } from "../../../providers/ApiProvider";
import { Typography } from "@humansignal/ui";
import { useSettingsCopy } from "../settingsCopy";

export const StartModelTraining = ({ backend }) => {
  const copy = useSettingsCopy();
  const api = useAPI();
  const [response, setResponse] = useState(null);

  const onStartTraining = useCallback(
    async (backend) => {
      const res = await api.callApi("trainMLBackend", {
        params: {
          pk: backend.id,
        },
      });

      setResponse(res.response || {});
    },
    [api],
  );

  return (
    <div className="max-w-[680px]">
      <Typography size="small" className="text-neutral-content-subtler">
        {copy(
          "You're about to manually trigger your model's training process. This action will start the learning phase based on how train method is implemented in the ML Backend. Proceed to begin this process.",
          "即将手动启动模型训练。训练过程取决于机器学习后端中 train 方法的实现。",
        )}
      </Typography>
      <Typography size="small" className="text-neutral-content-subtler mt-base mb-wide">
        {copy(
          "*Note: Currently, there is no built-in feedback loop within this interface for tracking the training progress. You'll need to monitor the model's training steps directly through the model's own tools and environment.",
          "此界面无法跟踪训练进度。请使用模型自身的工具和运行环境查看进度。",
        )}
      </Typography>

      {!response && (
        <Button
          onClick={() => {
            onStartTraining(backend);
          }}
        >
          {copy("Start Training", "开始训练")}
        </Button>
      )}

      {!!response && (
        <>
          <pre>{copy("Request Sent!", "请求已发送！")}</pre>
          <pre>
            {copy("Response: ", "响应：")}
            {JSON.stringify(response, null, 2)}
          </pre>
        </>
      )}
    </div>
  );
};
