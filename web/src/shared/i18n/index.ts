import { registerAreas } from './core';
import { common } from './areas/common';
import { landing } from './areas/landing';
import { workspace } from './areas/workspace';
import { plots } from './areas/plots';
import { explain } from './areas/explain';
import { pages } from './areas/pages';
import { monitoring } from './areas/monitoring';

registerAreas({ common, landing, workspace, plots, explain, pages, monitoring });

export * from './core';
