"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { TravelBuddyAPI } from "../lib/api";
import type { TravelProfile } from "../lib/types";

const STYLES = ["routard", "equilibre", "confort", "luxe"];
const RYTHMES = ["relax", "modéré", "intense"];
const COMPAGNIE = ["solo", "couple", "famille", "amis"];
const DEVISES = ["EUR", "USD", "GBP", "CHF", "JPY", "MAD"];
const REGIMES = ["végétarien", "vegan", "sans_gluten", "halal", "casher", "sans_lactose"];
const CUISINES = ["française", "italienne", "japonaise", "asiatique", "méditerranéenne", "locale", "street_food"];
const TRANSPORTS = ["avion", "train", "bus", "voiture", "bateau", "stop"];
const INTERETS = ["culture", "nature", "gastronomie", "shopping", "sport", "aventure", "randonnée", "photographie", "architecture", "plage", "histoire", "vie_nocturne"];

interface FormState {
  budget_quotidien_moyen: string;
  devise_preferee: string;
  style_voyage: string;
  rythme_prefere: string;
  regime_alimentaire: string[];
  cuisines_preferees: string[];
  etoiles_min_preferees: number;
  prefere_centre_ville: boolean;
  modes_transport_preferes: string[];
  centres_interet: string[];
  voyage_generalement_avec: string;
  nombre_enfants: string;
}

const EMPTY_FORM: FormState = {
  budget_quotidien_moyen: "",
  devise_preferee: "EUR",
  style_voyage: "",
  rythme_prefere: "",
  regime_alimentaire: [],
  cuisines_preferees: [],
  etoiles_min_preferees: 0,
  prefere_centre_ville: true,
  modes_transport_preferes: [],
  centres_interet: [],
  voyage_generalement_avec: "",
  nombre_enfants: "0",
};

export default function ProfilePage() {
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [profile, setProfile] = useState<TravelProfile | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);

  useEffect(() => {
    if (!TravelBuddyAPI.isAuthenticated()) {
      router.replace("/login");
      return;
    }
    const user = TravelBuddyAPI.getUser();
    if (!user) {
      router.replace("/login");
      return;
    }

    (async () => {
      try {
        const p: TravelProfile = await TravelBuddyAPI.getProfile(user.user_id);
        setProfile(p);
        setForm({
          budget_quotidien_moyen: p.budget_quotidien_moyen?.toString() ?? "",
          devise_preferee: p.devise_preferee ?? "EUR",
          style_voyage: p.style_voyage ?? "",
          rythme_prefere: p.rythme_prefere ?? "",
          regime_alimentaire: p.regime_alimentaire ?? [],
          cuisines_preferees: p.cuisines_preferees ?? [],
          etoiles_min_preferees: p.etoiles_min_preferees ?? 0,
          prefere_centre_ville: p.prefere_centre_ville ?? true,
          modes_transport_preferes: p.modes_transport_preferes ?? [],
          centres_interet: p.centres_interet ?? [],
          voyage_generalement_avec: p.voyage_generalement_avec ?? "",
          nombre_enfants: (p.nombre_enfants ?? 0).toString(),
        });
      } catch (e: any) {
        setError(e.message || "Impossible de charger le profil");
      } finally {
        setLoading(false);
      }
    })();
  }, [router]);

  function toggle(field: keyof FormState, value: string) {
    setForm((f) => {
      const arr = f[field] as string[];
      const next = arr.includes(value) ? arr.filter((v) => v !== value) : [...arr, value];
      return { ...f, [field]: next };
    });
  }

  async function handleSave() {
    const user = TravelBuddyAPI.getUser();
    if (!user) return;
    setSaving(true);
    setError(null);
    setSuccess(false);
    try {
      const payload = {
        budget_quotidien_moyen: form.budget_quotidien_moyen ? parseInt(form.budget_quotidien_moyen, 10) : null,
        devise_preferee: form.devise_preferee,
        style_voyage: form.style_voyage || null,
        rythme_prefere: form.rythme_prefere || null,
        regime_alimentaire: form.regime_alimentaire,
        cuisines_preferees: form.cuisines_preferees,
        etoiles_min_preferees: form.etoiles_min_preferees || null,
        prefere_centre_ville: form.prefere_centre_ville,
        modes_transport_preferes: form.modes_transport_preferes,
        centres_interet: form.centres_interet,
        voyage_generalement_avec: form.voyage_generalement_avec || null,
        nombre_enfants: form.nombre_enfants ? parseInt(form.nombre_enfants, 10) : 0,
      };
      const updated: TravelProfile = await TravelBuddyAPI.updateProfile(user.user_id, payload);
      setProfile(updated);
      setSuccess(true);
      setTimeout(() => setSuccess(false), 3000);
    } catch (e: any) {
      setError(e.message || "Échec de la sauvegarde");
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen bg-[#F5F5F0] flex items-center justify-center">
        <div className="text-center">
          <div className="inline-block animate-spin rounded-full h-12 w-12 border-b-2 border-[#2D2D2D]"></div>
          <p className="mt-4 text-[#666]">Chargement du profil...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#F5F5F0]">
      <div className="max-w-3xl mx-auto px-4 py-8">
        {/* Header */}
        <div className="flex items-center gap-4 mb-6">
          <button
            onClick={() => router.push("/chat")}
            className="text-sm text-[#666] hover:text-[#2D2D2D] transition-colors"
          >
            ← Retour au chat
          </button>
          <h1 className="text-2xl font-semibold text-[#2D2D2D]">Mon profil</h1>
        </div>

        {/* Bannières */}
        {error && (
          <div className="mb-4 bg-red-50 border border-red-200 text-red-700 rounded-lg px-4 py-3 text-sm">
            {error}
          </div>
        )}
        {success && (
          <div className="mb-4 bg-green-50 border border-green-200 text-green-700 rounded-lg px-4 py-3 text-sm">
            Préférences enregistrées ✓
          </div>
        )}

        {/* Carte Compte */}
        <section className="bg-white border border-[#E5E5DC] rounded-2xl p-6 mb-5">
          <h2 className="text-lg font-semibold text-[#2D2D2D] mb-3">Compte</h2>
          <div className="flex items-center gap-4">
            <div className="w-12 h-12 rounded-full bg-gradient-to-br from-[#C4B5A0] to-[#B4A590] flex items-center justify-center text-white text-lg font-semibold flex-shrink-0">
              {(profile?.prenom?.[0] ?? "?").toUpperCase()}
            </div>
            <div className="min-w-0">
              <p className="font-medium text-[#2D2D2D]">{profile?.prenom} {profile?.nom}</p>
              <p className="text-sm text-[#999] truncate">{profile?.email}</p>
            </div>
          </div>
        </section>

        {/* Carte Préférences */}
        <section className="bg-white border border-[#E5E5DC] rounded-2xl p-6 mb-5">
          <h2 className="text-lg font-semibold text-[#2D2D2D]">Préférences de voyage</h2>
          <p className="text-sm text-[#999] mt-1">Ces préférences personnalisent automatiquement les réponses de l'assistant.</p>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mt-5">
            {/* Budget + devise */}
            <div>
              <label className="block text-sm font-medium text-[#2D2D2D] mb-1.5">Budget par jour</label>
              <div className="flex gap-2">
                <input
                  type="number" min={0}
                  value={form.budget_quotidien_moyen}
                  onChange={(e) => setForm({ ...form, budget_quotidien_moyen: e.target.value })}
                  placeholder="ex. 120"
                  className="flex-1 border border-[#E5E5DC] rounded-lg px-3 py-2 text-sm text-[#2D2D2D] bg-white focus:outline-none focus:border-[#C4B5A0] focus:ring-1 focus:ring-[#C4B5A0]"
                />
                <select
                  value={form.devise_preferee}
                  onChange={(e) => setForm({ ...form, devise_preferee: e.target.value })}
                  className="w-24 border border-[#E5E5DC] rounded-lg px-2 py-2 text-sm text-[#2D2D2D] bg-white focus:outline-none focus:border-[#C4B5A0] focus:ring-1 focus:ring-[#C4B5A0]"
                >
                  {DEVISES.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </div>
            </div>

            {/* Style */}
            <div>
              <label className="block text-sm font-medium text-[#2D2D2D] mb-1.5">Style de voyage</label>
              <select
                value={form.style_voyage}
                onChange={(e) => setForm({ ...form, style_voyage: e.target.value })}
                className="w-full border border-[#E5E5DC] rounded-lg px-3 py-2 text-sm text-[#2D2D2D] bg-white focus:outline-none focus:border-[#C4B5A0] focus:ring-1 focus:ring-[#C4B5A0]"
              >
                <option value="">— Choisir —</option>
                {STYLES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </div>

            {/* Rythme */}
            <div>
              <label className="block text-sm font-medium text-[#2D2D2D] mb-1.5">Rythme préféré</label>
              <select
                value={form.rythme_prefere}
                onChange={(e) => setForm({ ...form, rythme_prefere: e.target.value })}
                className="w-full border border-[#E5E5DC] rounded-lg px-3 py-2 text-sm text-[#2D2D2D] bg-white focus:outline-none focus:border-[#C4B5A0] focus:ring-1 focus:ring-[#C4B5A0]"
              >
                <option value="">— Choisir —</option>
                {RYTHMES.map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            </div>

            {/* Compagnie */}
            <div>
              <label className="block text-sm font-medium text-[#2D2D2D] mb-1.5">Voyage généralement avec</label>
              <select
                value={form.voyage_generalement_avec}
                onChange={(e) => setForm({ ...form, voyage_generalement_avec: e.target.value })}
                className="w-full border border-[#E5E5DC] rounded-lg px-3 py-2 text-sm text-[#2D2D2D] bg-white focus:outline-none focus:border-[#C4B5A0] focus:ring-1 focus:ring-[#C4B5A0]"
              >
                <option value="">— Choisir —</option>
                {COMPAGNIE.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>

            {/* Enfants */}
            <div>
              <label className="block text-sm font-medium text-[#2D2D2D] mb-1.5">Nombre d'enfants</label>
              <input
                type="number" min={0}
                value={form.nombre_enfants}
                onChange={(e) => setForm({ ...form, nombre_enfants: e.target.value })}
                className="w-full border border-[#E5E5DC] rounded-lg px-3 py-2 text-sm text-[#2D2D2D] bg-white focus:outline-none focus:border-[#C4B5A0] focus:ring-1 focus:ring-[#C4B5A0]"
              />
            </div>

            {/* Étoiles */}
            <div>
              <label className="block text-sm font-medium text-[#2D2D2D] mb-1.5">Étoiles minimum (hôtel)</label>
              <div className="flex items-center gap-1.5">
                {[1, 2, 3, 4, 5].map((n) => (
                  <button
                    key={n} type="button"
                    onClick={() => setForm({ ...form, etoiles_min_preferees: form.etoiles_min_preferees === n ? 0 : n })}
                    className={`text-2xl leading-none transition-colors ${form.etoiles_min_preferees >= n ? "text-amber-400" : "text-[#E5E5DC]"}`}
                  >
                    ★
                  </button>
                ))}
                <span className="text-xs text-[#999] ml-1">
                  {form.etoiles_min_preferees === 0 ? "indifférent" : `${form.etoiles_min_preferees}+`}
                </span>
              </div>
            </div>
          </div>

          {/* Centre-ville */}
          <label className="flex items-center gap-2.5 mt-5 text-sm font-medium text-[#2D2D2D] cursor-pointer">
            <input
              type="checkbox"
              checked={form.prefere_centre_ville}
              onChange={(e) => setForm({ ...form, prefere_centre_ville: e.target.checked })}
              className="w-4 h-4 accent-[#2D2D2D]"
            />
            Préfère un hébergement en centre-ville
          </label>

          {/* Pastilles */}
          <ChipGroup title="Régime alimentaire" options={REGIMES}
            selected={form.regime_alimentaire} onToggle={(v) => toggle("regime_alimentaire", v)} />
          <ChipGroup title="Cuisines préférées" options={CUISINES}
            selected={form.cuisines_preferees} onToggle={(v) => toggle("cuisines_preferees", v)} />
          <ChipGroup title="Modes de transport" options={TRANSPORTS}
            selected={form.modes_transport_preferes} onToggle={(v) => toggle("modes_transport_preferes", v)} />
          <ChipGroup title="Centres d'intérêt" options={INTERETS}
            selected={form.centres_interet} onToggle={(v) => toggle("centres_interet", v)} />

          <button
            onClick={handleSave}
            disabled={saving}
            className="mt-6 w-full bg-[#2D2D2D] hover:bg-[#1a1a1a] text-white font-medium rounded-xl py-3 text-sm transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {saving ? "Enregistrement…" : "Enregistrer les préférences"}
          </button>
        </section>

        {/* Destinations (lecture seule) */}
        {(profile?.destinations_favorites?.length || profile?.destinations_blacklist?.length) ? (
          <section className="bg-white border border-[#E5E5DC] rounded-2xl p-6 mb-5">
            <h2 className="text-lg font-semibold text-[#2D2D2D] mb-2">Mes destinations</h2>
            {profile?.destinations_favorites?.length ? (
              <>
                <h3 className="text-xs uppercase tracking-wide text-[#999] mb-2 mt-3">Favorites</h3>
                <div className="flex flex-wrap gap-2">
                  {profile.destinations_favorites.map((d, i) => (
                    <span key={i} className="px-3 py-1.5 rounded-full text-sm bg-[#F5F5F0] text-[#666]">
                      {d.ville ? `${d.ville}, ` : ""}{d.pays}{d.note ? ` · ${d.note}★` : ""}
                    </span>
                  ))}
                </div>
              </>
            ) : null}
            {profile?.destinations_blacklist?.length ? (
              <>
                <h3 className="text-xs uppercase tracking-wide text-[#999] mb-2 mt-4">À éviter</h3>
                <div className="flex flex-wrap gap-2">
                  {profile.destinations_blacklist.map((d, i) => (
                    <span key={i} className="px-3 py-1.5 rounded-full text-sm bg-red-50 text-red-600">
                      {d.pays}
                    </span>
                  ))}
                </div>
              </>
            ) : null}
          </section>
        ) : null}
      </div>
    </div>
  );
}

function ChipGroup({ title, options, selected, onToggle }: {
  title: string; options: string[]; selected: string[]; onToggle: (v: string) => void;
}) {
  return (
    <div className="mt-5">
      <h3 className="text-xs uppercase tracking-wide text-[#999] mb-2">{title}</h3>
      <div className="flex flex-wrap gap-2">
        {options.map((opt) => {
          const isSel = selected.includes(opt);
          return (
            <button
              key={opt}
              type="button"
              onClick={() => onToggle(opt)}
              className={`px-3 py-1.5 rounded-full text-sm border transition-colors ${
                isSel
                  ? "bg-[#2D2D2D] text-white border-[#2D2D2D]"
                  : "bg-white text-[#666] border-[#E5E5DC] hover:border-[#C4B5A0] hover:text-[#2D2D2D]"
              }`}
            >
              {opt.replace(/_/g, " ")}
            </button>
          );
        })}
      </div>
    </div>
  );
}