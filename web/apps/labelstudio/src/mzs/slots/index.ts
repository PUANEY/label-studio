import { createContext, createElement, useContext, type ComponentType, type ReactNode } from "react";

export type ProjectSettingsCloseReason = "saved" | "cancel" | "escape" | "backdrop";

export interface ProjectSettingsSlotProps {
  projectId: number;
  tab?: string;
  onSaved?: () => void;
  onClose: (reason: ProjectSettingsCloseReason) => void;
}

export interface PrelabelTaskContext {
  taskId: number;
  generation: number;
  refreshPredictions: () => Promise<void>;
}

export interface PrelabelTriggerSlotProps {
  projectId: number;
  selectedTaskIds: readonly number[];
  taskContext?: PrelabelTaskContext;
}

export interface PrelabelPolicySlotProps {
  projectId: number;
}

export interface CreateDeliverySlotProps {
  projectId: number;
  selectedTaskIds: readonly number[];
  onCreated: (result: { jobId: string; deliveryId: string }) => void;
  onClose: () => void;
}

export interface MzsSlots {
  projectSettings?: ComponentType<ProjectSettingsSlotProps>;
  prelabelTrigger?: ComponentType<PrelabelTriggerSlotProps>;
  prelabelPolicy?: ComponentType<PrelabelPolicySlotProps>;
  createDelivery?: ComponentType<CreateDeliverySlotProps>;
}

const SlotsContext = createContext<Readonly<MzsSlots>>({});

export const MzsSlotsProvider = ({ slots, children }: { slots: Readonly<MzsSlots>; children: ReactNode }) =>
  createElement(SlotsContext.Provider, { value: slots }, children);

export const useMzsSlot = <Key extends keyof MzsSlots>(key: Key): MzsSlots[Key] => useContext(SlotsContext)[key];
