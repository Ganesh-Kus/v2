import React, { useState } from 'react';
import { Candle } from '../../types';
import { FileSpreadsheet, X, Upload, AlertCircle, CheckCircle } from 'lucide-react';

interface Props {
  isOpen: boolean;
  onClose: () => void;
  onUploadCsvCandles: (candles: Candle[], symbolName: string) => void;
}

export const CsvUploadModal: React.FC<Props> = ({ isOpen, onClose, onUploadCsvCandles }) => {
  const [csvText, setCsvText] = useState('');
  const [symbolName, setSymbolName] = useState('CUSTOM_SYMBOL');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [parsedCount, setParsedCount] = useState<number | null>(null);

  if (!isOpen) return null;

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setSymbolName(file.name.replace(/\.[^/.]+$/, '').toUpperCase());

    const reader = new FileReader();
    reader.onload = (event) => {
      const text = event.target?.result as string;
      setCsvText(text);
      parseCsv(text);
    };
    reader.readAsText(file);
  };

  const parseCsv = (text: string) => {
    try {
      setErrorMsg(null);
      const lines = text.trim().split('\n');
      if (lines.length < 2) {
        throw new Error('CSV file must have a header row and at least 1 data row.');
      }

      const header = lines[0].toLowerCase().split(',').map((h) => h.trim());
      const dateIdx = header.findIndex((h) => h.includes('date') || h.includes('time') || h.includes('timestamp'));
      const openIdx = header.findIndex((h) => h.includes('open'));
      const highIdx = header.findIndex((h) => h.includes('high'));
      const lowIdx = header.findIndex((h) => h.includes('low'));
      const closeIdx = header.findIndex((h) => h.includes('close'));
      const volIdx = header.findIndex((h) => h.includes('vol'));

      if (openIdx === -1 || highIdx === -1 || lowIdx === -1 || closeIdx === -1) {
        throw new Error('CSV must contain Open, High, Low, and Close columns.');
      }

      const parsedCandles: Candle[] = [];
      let baseTime = Math.floor(Date.now() / 1000) - lines.length * 300;

      for (let i = 1; i < lines.length; i++) {
        const row = lines[i].split(',').map((cell) => cell.trim());
        if (row.length < 4) continue;

        const open = parseFloat(row[openIdx]);
        const high = parseFloat(row[highIdx]);
        const low = parseFloat(row[lowIdx]);
        const close = parseFloat(row[closeIdx]);
        const volume = volIdx !== -1 ? parseFloat(row[volIdx]) || 1000 : 1000;

        if (isNaN(open) || isNaN(high) || isNaN(low) || isNaN(close)) continue;

        let timeVal = baseTime + i * 300;
        if (dateIdx !== -1 && row[dateIdx]) {
          const parsedDate = Date.parse(row[dateIdx]);
          if (!isNaN(parsedDate)) {
            timeVal = Math.floor(parsedDate / 1000);
          }
        }

        parsedCandles.push({
          time: timeVal,
          open,
          high,
          low,
          close,
          volume,
          dateStr: new Date(timeVal * 1000).toISOString(),
        });
      }

      if (parsedCandles.length === 0) {
        throw new Error('No valid candlestick data rows could be parsed.');
      }

      setParsedCount(parsedCandles.length);
      return parsedCandles;
    } catch (err: any) {
      setErrorMsg(err.message || 'Error parsing CSV file');
      setParsedCount(null);
      return null;
    }
  };

  const handleApply = () => {
    const candles = parseCsv(csvText);
    if (candles && candles.length > 0) {
      onUploadCsvCandles(candles, symbolName);
      onClose();
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4">
      <div className="w-full max-w-xl bg-[#1e222d] text-gray-200 rounded-xl border border-[#2a2e39] shadow-2xl overflow-hidden flex flex-col">
        <div className="p-4 border-b border-[#2a2e39] bg-[#181c27] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileSpreadsheet className="w-5 h-5 text-emerald-400" />
            <h2 className="text-lg font-semibold text-white">Upload Historical OHLCV CSV</h2>
          </div>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-white hover:bg-[#2a2e39] p-1.5 rounded-lg transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          <div>
            <label className="text-gray-300 font-medium block mb-1">Symbol Name</label>
            <input
              type="text"
              value={symbolName}
              onChange={(e) => setSymbolName(e.target.value.toUpperCase())}
              className="w-full bg-[#131722] border border-[#2a2e39] rounded px-3 py-2 text-white font-mono outline-none"
            />
          </div>

          <div className="border-2 border-dashed border-[#2a2e39] hover:border-blue-500 rounded-xl p-6 text-center cursor-pointer bg-[#131722]/50 transition-colors">
            <input
              type="file"
              accept=".csv,.txt"
              onChange={handleFileUpload}
              className="hidden"
              id="csv-file-input"
            />
            <label htmlFor="csv-file-input" className="cursor-pointer flex flex-col items-center gap-2">
              <Upload className="w-8 h-8 text-blue-400 mb-1" />
              <span className="font-semibold text-white text-sm">Click to select CSV file</span>
              <span className="text-gray-400 text-[11px]">
                Expected columns: Date, Open, High, Low, Close, Volume
              </span>
            </label>
          </div>

          <div>
            <label className="text-gray-400 block mb-1">Or Paste Raw CSV Data</label>
            <textarea
              rows={4}
              value={csvText}
              onChange={(e) => {
                setCsvText(e.target.value);
                parseCsv(e.target.value);
              }}
              placeholder={`date,open,high,low,close,volume\n2025-07-01 09:15,24200,24250,24180,24230,15000\n2025-07-01 09:20,24230,24280,24210,24265,18200`}
              className="w-full bg-[#131722] border border-[#2a2e39] rounded p-2.5 text-gray-200 font-mono text-[11px] outline-none"
            />
          </div>

          {errorMsg && (
            <div className="p-3 bg-rose-500/10 border border-rose-500/30 text-rose-400 rounded-lg flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          {parsedCount !== null && !errorMsg && (
            <div className="p-3 bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 rounded-lg flex items-center gap-2">
              <CheckCircle className="w-4 h-4 shrink-0" />
              <span>Successfully parsed {parsedCount} candlesticks for {symbolName}.</span>
            </div>
          )}
        </div>

        <div className="p-3 border-t border-[#2a2e39] bg-[#181c27] flex justify-between">
          <button
            onClick={onClose}
            className="px-4 py-2 rounded-lg bg-[#2a2e39] text-gray-300 hover:text-white font-medium"
          >
            Cancel
          </button>
          <button
            onClick={handleApply}
            disabled={!parsedCount}
            className={`px-5 py-2 rounded-lg font-bold transition-all ${
              parsedCount
                ? 'bg-blue-600 text-white hover:bg-blue-500 shadow-lg'
                : 'bg-gray-700 text-gray-500 cursor-not-allowed'
            }`}
          >
            Load Chart & Backtest
          </button>
        </div>
      </div>
    </div>
  );
};
