import React, { useState } from 'react';
import { AssetType, SymbolInfo } from '../../types';
import { INDIAN_SYMBOLS } from '../../utils/mockMarketData';
import { Search, X, TrendingUp, Layers, DollarSign } from 'lucide-react';

interface Props {
  isOpen: boolean;
  onClose: () => void;
  onSelectSymbol: (symbol: SymbolInfo) => void;
  currentSymbol: string;
}

export const SymbolSearchModal: React.FC<Props> = ({
  isOpen,
  onClose,
  onSelectSymbol,
  currentSymbol,
}) => {
  const [searchTerm, setSearchTerm] = useState('');
  const [activeTab, setActiveTab] = useState<AssetType | 'ALL'>('ALL');

  if (!isOpen) return null;

  const filteredSymbols = INDIAN_SYMBOLS.filter((s) => {
    const matchesSearch =
      s.symbol.toLowerCase().includes(searchTerm.toLowerCase()) ||
      s.name.toLowerCase().includes(searchTerm.toLowerCase()) ||
      s.sector.toLowerCase().includes(searchTerm.toLowerCase());

    const matchesTab = activeTab === 'ALL' || s.type === activeTab;

    return matchesSearch && matchesTab;
  });

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4">
      <div className="w-full max-w-2xl bg-[#1e222d] text-gray-200 rounded-xl border border-[#2a2e39] shadow-2xl overflow-hidden flex flex-col max-h-[85vh]">
        {/* Header & Search Input */}
        <div className="p-4 border-b border-[#2a2e39] bg-[#181c27]">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-lg font-semibold text-white flex items-center gap-2">
              <Search className="w-5 h-5 text-blue-400" />
              Symbol Search
            </h2>
            <button
              onClick={onClose}
              className="text-gray-400 hover:text-white hover:bg-[#2a2e39] p-1.5 rounded-lg transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          <div className="relative">
            <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search Indian Derivatives, NIFTY, BANKNIFTY, Stocks..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              autoFocus
              className="w-full bg-[#131722] border border-[#2a2e39] focus:border-blue-500 rounded-lg pl-9 pr-4 py-2.5 text-sm text-white placeholder-gray-500 outline-none transition-colors"
            />
          </div>

          {/* Asset Class Filter Tabs */}
          <div className="flex items-center gap-1.5 mt-3 overflow-x-auto text-xs pb-1">
            <button
              onClick={() => setActiveTab('ALL')}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                activeTab === 'ALL'
                  ? 'bg-blue-600 text-white'
                  : 'bg-[#2a2e39] text-gray-400 hover:text-white'
              }`}
            >
              All Assets
            </button>
            <button
              onClick={() => setActiveTab('INDEX_FUT')}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                activeTab === 'INDEX_FUT'
                  ? 'bg-blue-600 text-white'
                  : 'bg-[#2a2e39] text-gray-400 hover:text-white'
              }`}
            >
              Index Futures
            </button>
            <button
              onClick={() => setActiveTab('EQUITY')}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                activeTab === 'EQUITY'
                  ? 'bg-blue-600 text-white'
                  : 'bg-[#2a2e39] text-gray-400 hover:text-white'
              }`}
            >
              Equities
            </button>
            <button
              onClick={() => setActiveTab('COMMODITY')}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                activeTab === 'COMMODITY'
                  ? 'bg-blue-600 text-white'
                  : 'bg-[#2a2e39] text-gray-400 hover:text-white'
              }`}
            >
              Commodities (MCX)
            </button>
          </div>
        </div>

        {/* Results List */}
        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {filteredSymbols.length === 0 ? (
            <div className="p-8 text-center text-gray-500 text-sm">
              No matching Indian instruments found. Try another search.
            </div>
          ) : (
            filteredSymbols.map((s) => {
              const isSelected = s.symbol === currentSymbol;
              return (
                <div
                  key={s.symbol}
                  onClick={() => {
                    onSelectSymbol(s);
                    onClose();
                  }}
                  className={`flex items-center justify-between p-3 rounded-lg cursor-pointer transition-all ${
                    isSelected
                      ? 'bg-blue-600/20 border border-blue-500/40'
                      : 'hover:bg-[#2a2e39]/60 border border-transparent'
                  }`}
                >
                  <div className="flex items-center gap-3">
                    <div
                      className={`w-9 h-9 rounded-lg flex items-center justify-center font-bold text-xs ${
                        s.exchange === 'MCX'
                          ? 'bg-amber-500/20 text-amber-400'
                          : s.type === 'INDEX_FUT'
                          ? 'bg-blue-500/20 text-blue-400'
                          : 'bg-purple-500/20 text-purple-400'
                      }`}
                    >
                      {s.exchange}
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-white text-sm">{s.symbol}</span>
                        <span className="text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-[#2a2e39] text-gray-400 border border-gray-700">
                          {s.type}
                        </span>
                      </div>
                      <div className="text-xs text-gray-400">{s.name}</div>
                    </div>
                  </div>

                  <div className="text-right">
                    <div className="text-sm font-medium text-gray-200">
                      ₹{s.basePrice.toLocaleString('en-IN')}
                    </div>
                    <div className="text-xs text-gray-400">Lot Size: {s.lotSize}</div>
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* Footer info */}
        <div className="p-3 border-t border-[#2a2e39] bg-[#181c27] text-xs text-gray-400 flex justify-between items-center">
          <span>Real-time NSE / MCX Derivative Feed</span>
          <span>Tick Size: ₹0.05</span>
        </div>
      </div>
    </div>
  );
};
