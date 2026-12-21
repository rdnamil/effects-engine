import {
  ButtonItem,
  SliderField,
  PanelSection,
  PanelSectionRow,
  Navigation,
  staticClasses
} from "@decky/ui";
import {
  addEventListener,
  removeEventListener,
  callable,
  definePlugin,
  toaster,
  call
  // routerHook
} from "@decky/api"
import { useState } from "react";
import { FaShip } from "react-icons/fa";

function Content() {
  const [color, setColor] = useState({ hue: 0 });

  return (
    <PanelSection>
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          onClick={() => { call<[boolean], void>("celebrate", true).catch(console.error); }}>Celebrate!</ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <SliderField
          label="Color"
          value={color["hue"]}
          min={0}
          max={359}
          step={0}
          onChange={(hue) => {
            setColor({ hue: hue });
            call<[number], void>("paint", hue).catch(console.error);
          }}/>
      </PanelSectionRow>
    </PanelSection>
  );
};

export default definePlugin(() => {
  console.log("Template plugin initializing, this is called once on frontend startup")

  let lastActive = false;
  let lastProgress = -1;

  const download = SteamClient.Downloads.RegisterForDownloadOverview((overview: any) => {
    const active = overview.update_state == "Downloading" &&
    !overview.paused &&
    !overview.update_is_upload;

    const raw = active? (overview.overall_percent_complete ?? 0) /100 : 0;
    const progress = Math.min(Math.max(raw, 0), 1);

    if (active == lastActive && progress == lastProgress) return;
    lastActive = active;
    lastProgress = progress;

    call<[boolean, number], void>("progressBar", active, progress).catch(console.error);
  });

  const notification = SteamClient.Notifications.RegisterForNotifications(() => {
    call<[boolean], void>("celebrate", true).catch(console.error);
  });

  return {
    name: "Effects Engine",
    titleView: <>"Effects Engine"</>,
    content: <Content />,
    icon: <FaShip />,
    onDismount() {
      console.log("Unloading")
      download?.unregister();
      notification?.unregister();
    },
  };
});
