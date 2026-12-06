import { beforeEach, describe, expect, it } from 'vitest';
import { useWorkspace } from './store';

describe('workspace store', () => {
  beforeEach(() => useWorkspace.setState({ from: null, to: null, run: null, showChange: false }));

  it('runs only with both dates', () => {
    useWorkspace.getState().runAnalysis();
    expect(useWorkspace.getState().run).toBeNull();
    useWorkspace.getState().setDates('2025-06-10', '2025-08-05');
    useWorkspace.getState().runAnalysis();
    expect(useWorkspace.getState().run).toEqual({ from: '2025-06-10', to: '2025-08-05' });
  });

  it('drops the old result when dates change', () => {
    const s = useWorkspace.getState();
    s.setDates('2025-06-10', '2025-08-05');
    s.runAnalysis();
    s.setDates('2025-06-10', '2025-07-12');
    expect(useWorkspace.getState().run).toBeNull();
  });
});
