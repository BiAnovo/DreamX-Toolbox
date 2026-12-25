<script setup lang="ts">
import {
  NConfigProvider,
  NDialogProvider,
  NLoadingBarProvider,
  NMessageProvider,
  NNotificationProvider,
  darkTheme,
  dateEnUS,
  dateZhCN,
  enUS,
  zhCN,
} from "naive-ui";
import { computed } from "vue";

import { useI18n } from "@/i18n";
import { useTheme } from "@/shell/useTheme";
import { buildNaiveThemeOverrides } from "./styles/naive-theme";

const { themeMode, colorPalette, isDark } = useTheme();
const { isEn } = useI18n();

const themeOverrides = computed(() =>
  buildNaiveThemeOverrides(themeMode.value, colorPalette.value),
);
</script>

<template>
  <NConfigProvider
    abstract
    :locale="isEn ? enUS : zhCN"
    :date-locale="isEn ? dateEnUS : dateZhCN"
    :theme="isDark ? darkTheme : null"
    :theme-overrides="themeOverrides"
    :inline-theme-disabled="true"
  >
    <NLoadingBarProvider>
      <NDialogProvider>
        <NNotificationProvider placement="bottom-right" :container-style="{ bottom: '36px' }">
          <NMessageProvider placement="top" :duration="4000">
            <slot />
          </NMessageProvider>
        </NNotificationProvider>
      </NDialogProvider>
    </NLoadingBarProvider>
  </NConfigProvider>
</template>
