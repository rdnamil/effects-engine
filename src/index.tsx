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

  // Add an event listener to the "timer_event" event from the backend
//   const listener = addEventListener<[
//     test1: string,
//     test2: boolean,
//     test3: number
//   ]>("timer_event", (test1, test2, test3) => {
//     console.log("Template got timer_event with:", test1, test2, test3)
//     toaster.toast({
//       title: "template got timer_event",
//       body: `${test1}, ${test2}, ${test3}`
//     });
//   });

  return {
    name: "Effects Engine",
    titleView: <>"Effects Engine"</>,
    content: <Content />,
    icon: <FaShip />,
    onDismount() {
      console.log("Unloading")
      // removeEventListener("timer_event", listener);
    },
  };
});
