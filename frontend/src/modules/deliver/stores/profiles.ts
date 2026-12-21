import { defineStore } from "pinia";

import { api } from "@/api/client";
import type { DeliveryProfile, DeliveryProfileCreate, DeliveryProfileUpdate } from "@/api/types";

export const useProfileStore = defineStore("profiles", {
  state: () => ({
    profiles: [] as DeliveryProfile[],
    selectedId: null as string | null,
    loading: false,
    busy: false,
    error: null as string | null,
  }),
  getters: {
    selected(state): DeliveryProfile | null {
      return state.profiles.find((profile) => profile.id === state.selectedId) ?? state.profiles[0] ?? null;
    },
  },
  actions: {
    async load(signal?: AbortSignal): Promise<void> {
      this.loading = true;
      this.error = null;
      try {
        this.profiles = await api.profiles(signal);
        if (!this.selectedId || !this.profiles.some((profile) => profile.id === this.selectedId)) {
          this.selectedId = this.profiles[0]?.id ?? null;
        }
      } catch (error) {
        this.error = error instanceof Error ? error.message : "目录预设读取失败";
        throw error;
      } finally {
        this.loading = false;
      }
    },
    select(id: string | null): void {
      this.selectedId = id;
    },
    async create(payload: DeliveryProfileCreate): Promise<DeliveryProfile> {
      return this.runMutation(async () => {
        const profile = await api.createProfile(payload);
        this.profiles.push(profile);
        this.profiles.sort((left, right) => Number(right.built_in) - Number(left.built_in) || left.name.localeCompare(right.name, "zh-CN"));
        this.selectedId = profile.id;
        return profile;
      });
    },
    async update(id: string, payload: DeliveryProfileUpdate): Promise<DeliveryProfile> {
      return this.runMutation(async () => {
        const profile = await api.updateProfile(id, payload);
        const index = this.profiles.findIndex((item) => item.id === id);
        if (index >= 0) this.profiles[index] = profile;
        return profile;
      });
    },
    async remove(id: string): Promise<void> {
      await this.runMutation(async () => {
        await api.deleteProfile(id);
        this.profiles = this.profiles.filter((profile) => profile.id !== id);
        this.selectedId = this.profiles[0]?.id ?? null;
      });
    },
    async runMutation<T>(operation: () => Promise<T>): Promise<T> {
      this.busy = true;
      this.error = null;
      try {
        return await operation();
      } catch (error) {
        this.error = error instanceof Error ? error.message : "目录预设操作失败";
        throw error;
      } finally {
        this.busy = false;
      }
    },
  },
});
