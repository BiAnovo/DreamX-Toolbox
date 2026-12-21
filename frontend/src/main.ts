import { createPinia } from "pinia";
import { createApp } from "vue";

import App from "./App.vue";
import "./styles/base.scss";

createApp(App).use(createPinia()).mount("#app");
