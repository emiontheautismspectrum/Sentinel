import { getJson } from '@/shared/api/http';
import { PlotsDto } from './dto';
import { toPlots } from './adapter';

export const fetchPlots = async () => toPlots(await getJson('/plots', PlotsDto));
