import { getJson } from '@/shared/api/http';
import { env } from '@/shared/config/env';
import { AnalysisDto } from './dto';
import { toAnalysis } from './adapter';
import { liveAnalysis } from '@/entities/live/api';

export const fetchAnalysis = async (from: string, to: string) => (env.live ? liveAnalysis(from, to) : toAnalysis(await getJson('/analyses', AnalysisDto, { from, to })));
