import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { demoFlags } from '@/shared/config/env';

export type Quality = 'auto' | 'high' | '2d';

interface WorkspaceState {
  from: string | null;
  to: string | null;
  /** Пара, для которой нажали «Показать изменения». null — результата нет. */
  run: { from: string; to: string } | null;
  showChange: boolean;
  focusZone: number;
  fallbackCompare: boolean;
  quality: Quality;
  simulateError: boolean;
  setDates: (from: string, to: string) => void;
  runAnalysis: () => void;
  setShowChange: (v: boolean) => void;
  focusZoneNow: () => void;
  setFallbackCompare: (v: boolean) => void;
  setQuality: (q: Quality) => void;
  setSimulateError: (v: boolean) => void;
}

export const useWorkspace = create<WorkspaceState>()(
  persist(
    (set, get) => ({
      from: null, to: null, run: null, showChange: false, focusZone: 0, fallbackCompare: false, quality: 'auto', simulateError: false,
      // Смена дат убирает старый результат — до появления нового сводки нет.
      setDates: (from, to) => set({ from, to, run: null, showChange: false, focusZone: 0 }),
      runAnalysis: () => { const { from, to } = get(); if (from && to) set({ run: { from, to } }); },
      setShowChange: (showChange) => set({ showChange }),
      focusZoneNow: () => set((s) => ({ focusZone: s.focusZone + 1 })),
      setFallbackCompare: (fallbackCompare) => set({ fallbackCompare }),
      setQuality: (quality) => set({ quality }),
      setSimulateError: (simulateError) => { demoFlags.failAnalysis = simulateError; set({ simulateError }); },
    }),
    {
      name: 'uzspace-settings',
      partialize: (s) => ({ quality: s.quality }), // в localStorage — только пользовательские настройки
    },
  ),
);
