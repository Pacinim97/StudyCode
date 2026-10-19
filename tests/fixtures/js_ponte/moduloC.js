// moduloC.js — higher-order che produce l'output
import { formattaCVE } from './moduloB.js';
export const report = (lista) => lista.map(formattaCVE).join('\n');
