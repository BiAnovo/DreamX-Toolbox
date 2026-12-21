<script setup lang="ts">
import {
  NConfigProvider,
  NDialogProvider,
  NLoadingBarProvider,
  NMessageProvider,
  NNotificationProvider,
  darkTheme,
  dateZhCN,
  zhCN,
} from "naive-ui";

import { useTheme } from "@/shell/useTheme";
import { naiveLightThemeOverrides, naiveThemeOverrides } from "./styles/naive-theme";

const { isDark } = useTheme();
</script>

<template>
  <NConfigProvider
    abstract
    :locale="zhCN"
    :date-locale="dateZhCN"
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
