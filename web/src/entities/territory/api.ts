import { getJson } from '@/shared/api/http';
import { env } from '@/shared/config/env';
import { DatesDto, TerritoryDto } from './dto';
import { toAvailableDates, toTerritory } from './adapter';
import { liveDates, liveTerritory } from '@/entities/live/api';

export const fetchTerritory = async () => (env.live ? liveTerritory() : toTerritory(await getJson('/territory', TerritoryDto)));
export const fetchDates = async () => (env.live ? liveDates() : toAvailableDates(await getJson('/dates', DatesDto)));
