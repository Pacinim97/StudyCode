import { crea } from './lib/index.js';
import * as tipi from './lib/tipi.js';
import avvio from './lib/def.js';
const { aiuto } = require('./lib/util');
const path = require('path');

function principale() {
  const c = crea();
  const k = new tipi.Carrello();
  k.aggiungi(aiuto(1));
  avvio();
  return path.join('a', 'b');
}

principale();
