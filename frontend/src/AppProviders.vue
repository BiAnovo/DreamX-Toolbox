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

import { useI18n } from "@/i18n";
import { useTheme } from "@/shell/useTheme";
import { naiveLightThemeOverrides, naiveThemeOverrides } from "./styles/naive-theme";

const { isDark } = useTheme();
const { isEn } = useI18n();
</script>

<template>
  <NConfigProvider
    abstract
    :locale="isEn ? enUS : zhCN"
    :date-locale="isEn ? dateEnUS : dateZhCN"
    :theme="isDark ? darkTheme : null"
    :theme-overrides="isDark ? naiveThemeOverrides : naiveLightThemeOverrides"
    :inline-theme-disabled="true"
  >
    <NLoadingBarProvider>
      <NDialogProvider>
        <NNotificationProvider placement="bottom-right">
          <NMessageProvider placement="top" :duration="4000">
            <slot />
          </NMessageProvider>
        </NNotificationProvider>
      </NDialogProvider>
    </NLoadingBarProvider>
  </NConfigProvider>
</template>
