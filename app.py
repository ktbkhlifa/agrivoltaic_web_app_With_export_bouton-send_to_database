# app.py (v2.1 - Supabase Full Data Upload)

import os
import json
from flask import Flask, request, jsonify, render_template, send_from_directory, Response
import simulation_core as core
from datetime import datetime
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderUnavailable
from supabase import create_client, Client
import pandas as pd

# --- Configuration de Supabase ---
SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://ahctrxxlinonkyauzpyb.supabase.co")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImFoY3RyeHhsaW5vbmt5YXV6cHliIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NTYzMDU4MjksImV4cCI6MjA3MTg4MTgyOX0.J1CRnSk56jxb0zkm1TTNU9DQCHQMa3pbpGKkM6qmV5E")

supabase: Client = None
try:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    print("Successfully connected to Supabase.")
except Exception as e:
    print(f"Failed to connect to Supabase: {e}")

# Variables globales pour stocker temporairement les dernières données
last_simulation_df = None
last_simulation_inputs = None
last_simulation_results = None

# ... (les fonctions _generate_..._comment restent les mêmes, pas besoin de les afficher ici) ...
def _generate_water_comment_v3(water_savings_percent, et_open_mm, et_agri_mm, lang='en'):
    """Generates a detailed, tiered, multilingual comment on water savings."""
    
    text_fragments = {
        'en': {
            'prefix': "The annual water saving is {percent:.1f}%, which is considered a {level} saving. This translates to a reduction of {mm:.0f} mm in evapotranspiration, or about {tonnes:.0f} tonnes of water saved per hectare per year, strengthening the farm's water resilience.",
            'levels': {'negligible': "negligible", 'modest': "modest", 'significant': "significant", 'very_important': "very important", 'exceptional': "exceptional"}
        },
        'it': {
            'prefix': "Il risparmio idrico annuale è del {percent:.1f}%, considerato un risparmio {level}. Ciò si traduce in una riduzione di {mm:.0f} mm di evapotraspirazione, ovvero circa {tonnes:.0f} tonnellate di acqua risparmiate per ettaro all'anno, rafforzando la resilienza idrica dell'azienda.",
            'levels': {'negligible': "trascurabile", 'modest': "modesto", 'significant': "significativo", 'very_important': "molto importante", 'exceptional': "eccezionale"}
        }
    }
    
    saved_mm = et_open_mm - et_agri_mm
    saved_tonnes_per_ha = saved_mm * 10

    if water_savings_percent < 5:
        level_key = "negligible"
        tag = "warn"
    elif water_savings_percent < 10:
        level_key = "modest"
        tag = "good"
    elif water_savings_percent < 20:
        level_key = "significant"
        tag = "good"
    elif water_savings_percent < 30:
        level_key = "very_important"
        tag = "good"
    else:
        level_key = "exceptional"
        tag = "good"
    
    selected_lang = text_fragments.get(lang, text_fragments['en'])
    level_text = selected_lang['levels'][level_key]
    
    text = selected_lang['prefix'].format(percent=water_savings_percent, level=level_text, mm=saved_mm, tonnes=saved_tonnes_per_ha)
    
    return {'title_key': 'water_comment_title', 'text': text, 'tag': tag}


def _generate_temp_comment_v4(temp_agri, peak_temp_open, crop_params, lang='en'):
    """Generates a highly nuanced, multilingual analysis of temperature."""
    
    text_fragments = {
        'en': {
            'prefix': "The panels provide {cooling_desc}, bringing the peak temperature to {temp_agri:.1f}°C. For {crop_name}, this temperature is {crop_impact}",
            'cooling': {'none': "an almost non-existent cooling effect", 'moderate': "a moderate cooling effect", 'beneficial': "a beneficial cooling effect"},
            'impact': {
                'ideal': "maintained within its ideal comfort range of {min}-{max}°C.",
                'hot_slight': "slightly above its comfort threshold of {max}°C, but the risk of stress is low.",
                'hot_moderate': "notably above its comfort threshold of {max}°C, indicating a moderate heat stress risk.",
                'hot_high': "significantly above its comfort threshold of {max}°C, creating a high heat stress risk.",
                'cold_slight': "slightly below its comfort range of {min}°C, which is generally well-tolerated.",
                'cold_moderate': "potentially too cool, being {diff:.1f}°C below the minimum threshold, which could slow its growth."
            }
        },
        'it': {
            'prefix': "I pannelli forniscono {cooling_desc}, portando la temperatura di picco a {temp_agri:.1f}°C. Per {crop_name}, questa temperatura è {crop_impact}",
            'cooling': {'none': "un effetto di raffreddamento quasi inesistente", 'moderate': "un moderato effetto di raffreddamento", 'beneficial': "un benefico effetto di raffreddamento"},
            'impact': {
                'ideal': "mantenuta nel suo intervallo di comfort ideale di {min}-{max}°C.",
                'hot_slight': "leggermente al di sopra della sua soglia di comfort di {max}°C, ma il rischio di stress è basso.",
                'hot_moderate': "notevolmente al di sopra della sua soglia di comfort di {max}°C, indicando un moderato rischio di stress da calore.",
                'hot_high': "significativamente al di sopra della sua soglia di comfort di {max}°C, creando un elevato rischio di stress da calore.",
                'cold_slight': "leggermente al di sotto del suo intervallo di comfort di {min}°C, che è generalmente ben tollerato.",
                'cold_moderate': "potenzialmente troppo fresca, essendo {diff:.1f}°C sotto la soglia minima, il che potrebbe rallentarne la crescita."
            }
        }
    }
    
    selected_lang = text_fragments.get(lang, text_fragments['en'])
    
    temp_min_crop = crop_params['temp_min']
    temp_max_crop = crop_params['temp_max']
    crop_name = crop_params.get('name', 'the crop')
    cooling_effect = peak_temp_open - temp_agri

    if cooling_effect < 0.5: cooling_key = 'none'
    elif cooling_effect < 1.5: cooling_key = 'moderate'
    else: cooling_key = 'beneficial'
    
    if temp_agri >= temp_min_crop and temp_agri <= temp_max_crop:
        impact_key, tag, impact_values = 'ideal', 'good', {'min': temp_min_crop, 'max': temp_max_crop}
    elif temp_agri > temp_max_crop:
        diff_from_max = temp_agri - temp_max_crop
        if diff_from_max <= 2: impact_key, tag, impact_values = 'hot_slight', 'good', {'max': temp_max_crop}
        elif diff_from_max <= 5: impact_key, tag, impact_values = 'hot_moderate', 'warn', {'max': temp_max_crop}
        else: impact_key, tag, impact_values = 'hot_high', 'bad', {'max': temp_max_crop}
    else: # temp_agri < temp_min_crop
        diff_from_min = temp_min_crop - temp_agri
        if diff_from_min <= 3: impact_key, tag, impact_values = 'cold_slight', 'good', {'min': temp_min_crop}
        else: impact_key, tag, impact_values = 'cold_moderate', 'warn', {'min': temp_min_crop, 'diff': diff_from_min}

    cooling_text = selected_lang['cooling'][cooling_key]
    impact_text = selected_lang['impact'][impact_key].format(**impact_values)
    
    text = selected_lang['prefix'].format(cooling_desc=cooling_text, temp_agri=temp_agri, crop_name=crop_name, crop_impact=impact_text)
    
    return {'title_key': 'temp_comment_title', 'text': text, 'tag': tag}


def _generate_dli_comment_v3(dli_agri, dli_open, peak_temp_open, crop_params, lang='en'):
    """Generates a three-dimensional, multilingual analysis of DLI."""
    
    text_fragments = {
        'en': {
            'prefix': "The system provides {shading_desc} ({shading_percent:.0f}%), resulting in a DLI of {dli_agri:.1f} mol/m²/day. For {crop_name}, this light level is {light_level_desc} (optimal range: {dli_min}-{dli_max}). {climate_context}",
            'shading': {'none': "almost no shade", 'light': "light shade", 'moderate': "moderate shade", 'significant': "significant shade"},
            'level': {'critical': "critically low", 'low': "below the recommended threshold", 'ideal': "ideal", 'abundant': "abundant, even with shading"},
            'context': {
                'hot_low_shade': "In a hot climate like this (peaks at {peak_temp:.0f}°C), such light shading might not offer sufficient thermal protection.",
                'hot_good_shade': "In a hot climate like this (peaks at {peak_temp:.0f}°C), this shade is particularly beneficial for protecting the crop.",
                'temperate_high_shade': "In a temperate climate (peaks at {peak_temp:.0f}°C), such strong shading risks limiting yield if light is already a limiting factor.",
                'temperate_low_shade': "In a temperate climate (peaks at {peak_temp:.0f}°C), minimal shading is a logical strategy to maximize the crop's light exposure."
            }
        },
        'it': {
            'prefix': "Il sistema fornisce {shading_desc} ({shading_percent:.0f}%), risultando in un DLI di {dli_agri:.1f} mol/m²/giorno. Per {crop_name}, questo livello di luce è {light_level_desc} (intervallo ottimale: {dli_min}-{dli_max}). {climate_context}",
            'shading': {'none': "un'ombreggiatura quasi nulla", 'light': "un'ombreggiatura leggera", 'moderate': "un'ombreggiatura moderata", 'significant': "un'ombreggiatura significativa"},
            'level': {'critical': "criticamente basso", 'low': "inferiore alla soglia raccomandata", 'ideal': "ideale", 'abundant': "abbondante, anche con l'ombreggiatura"},
            'context': {
                'hot_low_shade': "In un clima caldo come questo (picchi a {peak_temp:.0f}°C), un'ombreggiatura così leggera potrebbe non offrire una protezione termica sufficiente.",
                'hot_good_shade': "In un clima caldo come questo (picchi a {peak_temp:.0f}°C), questa ombreggiatura è particolarmente vantaggiosa per proteggere la coltura.",
                'temperate_high_shade': "In un clima temperato (picchi a {peak_temp:.0f}°C), un'ombreggiatura così forte rischia di limitare la resa se la luce è già un fattore limitante.",
                'temperate_low_shade': "In un clima temperato (picchi a {peak_temp:.0f}°C), un'ombreggiatura minima è una strategia logica per massimizzare l'esposizione alla luce della coltura."
            }
        }
    }
    
    selected_lang = text_fragments.get(lang, text_fragments['en'])

    dli_min = crop_params['dli_min']
    dli_max = crop_params['dli_max']
    crop_name = crop_params.get('name', "the crop")
    
    shading_percent = (1 - (dli_agri / dli_open)) * 100 if dli_open > 0 else 0
    if shading_percent < 5: shading_key = 'none'
    elif shading_percent < 15: shading_key = 'light'
    elif shading_percent < 30: shading_key = 'moderate'
    else: shading_key = 'significant'
    
    if dli_agri < dli_min * 0.8: level_key, tag = 'critical', 'bad'
    elif dli_agri < dli_min: level_key, tag = 'low', 'warn'
    elif dli_agri <= dli_max: level_key, tag = 'ideal', 'good'
    else: level_key, tag = 'abundant', 'good'

    context_key, context_text = None, ""
    if peak_temp_open > 30:
        if shading_percent < 10: context_key = 'hot_low_shade'
        else: context_key = 'hot_good_shade'
    else:
        if shading_percent > 20 and dli_agri < dli_min: context_key = 'temperate_high_shade'
        elif shading_percent < 5: context_key = 'temperate_low_shade'
    
    if context_key:
        context_text = selected_lang['context'][context_key].format(peak_temp=peak_temp_open)
        
    shading_text = selected_lang['shading'][shading_key]
    level_text = selected_lang['level'][level_key]
    
    text = selected_lang['prefix'].format(shading_desc=shading_text, shading_percent=shading_percent, dli_agri=dli_agri, crop_name=crop_name, light_level_desc=level_text, dli_min=dli_min, dli_max=dli_max, climate_context=context_text)
    
    return {'title_key': 'dli_comment_title', 'text': text, 'tag': tag}

# --- Configuration ---
app = Flask(__name__, template_folder='templates', static_folder='static')
app.config['LANGUAGES_FOLDER'] = 'languages'

@app.route('/get_location_name', methods=['POST'])
def get_location_name():
    try:
        data = request.json
        lat = data.get('lat')
        lon = data.get('lon')
        if not lat or not lon: return jsonify({'error': 'Latitude and Longitude are required.'}), 400
        geolocator = Nominatim(user_agent="agrivoltaic_app_v2.1")
        location = geolocator.reverse(f"{lat}, {lon}", exactly_one=True, timeout=10)
        return jsonify({'location_name': location.address}) if location else jsonify({'location_name': 'Location name not found.'})
    except GeocoderUnavailable: return jsonify({'error': 'Geocoding service is unavailable.'}), 503
    except Exception as e: return jsonify({'error': str(e)}), 500

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/simulate', methods=['POST'])
def simulate():
    global last_simulation_df, last_simulation_inputs, last_simulation_results
    try:
        params = request.json
        # ... (le reste de la fonction simulate reste identique) ...
        sys_params = params['sys_params']
        crop_params = params['crop_params']
        mode = params['mode']
        custom_pitch = params.get('custom_pitch')
        lang = params.get('lang', 'en')

        df_env = core.fetch_pvgis_data(sys_params['latitude'], sys_params['longitude'], sys_params['altitude'])
        if df_env is None:
            return jsonify({'error': "Error fetching data from PVGIS."}), 500
        
        results = {}
        graph_data = {}
        analysis_comments = []

        if mode == 'Optimization':
            opt_results, graph_data = core.run_optimization_analysis(df_env, sys_params, crop_params)
            best_pitch = opt_results['pitch']
            temp_results, _, df_sim_results = core.run_single_pitch_analysis(df_env, sys_params, crop_params, best_pitch)
            last_simulation_df = df_sim_results
            results.update(temp_results)
            results.update(opt_results)
            water_savings_value = results['water_savings_percent']
        else:
            if not custom_pitch or custom_pitch <= 0:
                return jsonify({'error': 'Invalid custom pitch value.'}), 400
            results, graph_data, df_sim_results = core.run_single_pitch_analysis(df_env, sys_params, crop_params, custom_pitch)
            last_simulation_df = df_sim_results
            water_savings_value = results['water_savings']
        
        analysis_comments.append(_generate_water_comment_v3(water_savings_value, results['et_open'], results['et_agri'], lang))
        analysis_comments.append(_generate_temp_comment_v4(results['peak_temp_agri'], results['peak_temp_open'], crop_params, lang))
        analysis_comments.append(_generate_dli_comment_v3(results['dli_agri'], results['dli_open'], results['peak_temp_open'], crop_params, lang))
        
        last_simulation_inputs = params
        last_simulation_results = results
        
        return jsonify({
            'results': results,
            'graph_data': graph_data,
            'analysis_comments': analysis_comments
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

# --- [ROUTE MODIFIÉE POUR SUPABASE] ---
@app.route('/save_to_supabase', methods=['POST'])
def save_to_supabase():
    global last_simulation_inputs, last_simulation_results, last_simulation_df, supabase

    if supabase is None: return jsonify({'error': 'Supabase client is not initialized.'}), 500
    if last_simulation_df is None: return jsonify({'error': 'No simulation data to save.'}), 400

    try:
        # --- Étape 1: Insérer le résumé de la simulation et obtenir son ID ---
        summary_data = {
            'simulation_mode': last_simulation_inputs.get('mode'),
            'latitude': last_simulation_inputs['sys_params'].get('latitude'),
            'longitude': last_simulation_inputs['sys_params'].get('longitude'),
            'altitude': last_simulation_inputs['sys_params'].get('altitude'),
            'panel_width': last_simulation_inputs['sys_params'].get('panel_width'),
            'pivot_height': last_simulation_inputs['sys_params'].get('pivot_height'),
            'max_tilt': last_simulation_inputs['sys_params'].get('max_tilt'),
            'axis_azimuth': last_simulation_inputs['sys_params'].get('axis_azimuth'),
            'pitch_simulated': last_simulation_inputs.get('custom_pitch') if last_simulation_inputs.get('mode') == 'Custom' else last_simulation_results.get('pitch'),
            'crop_name': last_simulation_inputs['crop_params'].get('name'),
            'water_savings_percent': last_simulation_results.get('water_savings_percent') or last_simulation_results.get('water_savings'),
            'dli_under_panels': last_simulation_results.get('dli_agri'),
            'dli_open_field': last_simulation_results.get('dli_open'),
            'peak_temp_under_panels': last_simulation_results.get('peak_temp_agri'),
            'peak_temp_open_field': last_simulation_results.get('peak_temp_open'),
            'et_under_panels_mm': last_simulation_results.get('et_agri'),
            'et_open_field_mm': last_simulation_results.get('et_open')
        }
        
        # Le `.execute()` renvoie un objet. On accède aux données avec .data
        response = supabase.table('simulations').insert(summary_data).execute()
        
        # Vérifier si l'insertion a réussi et récupérer l'ID
        if response.data and len(response.data) > 0:
            simulation_id = response.data[0]['id']
        else:
            raise Exception("Failed to insert summary data or retrieve its ID.")

        # --- Étape 2: Préparer et insérer les données horaires ---
        df_hourly = last_simulation_df.copy()
        
        # Sélectionner et renommer les colonnes
        columns_to_keep = {
            'ghi': 'ghi_open_field',
            'avg_ghi_agrivoltaic': 'ghi_agrivoltaic',
            'temp_air': 'temp_open_field',
            'temp_agrivoltaic': 'temp_agrivoltaic',
            'wind_speed': 'wind_speed',
            'relative_humidity': 'relative_humidity',
            'panel_tilt': 'panel_tilt'
        }
        df_hourly = df_hourly[list(columns_to_keep.keys())].rename(columns=columns_to_keep)
        
        # Ajouter la colonne de l'ID de la simulation (la clé étrangère)
        df_hourly['simulation_id'] = simulation_id
        
        # Convertir le timestamp de l'index en une colonne de type string
        df_hourly['timestamp'] = df_hourly.index.strftime('%Y-%m-%dT%H:%M:%S%z')
        
        # Convertir le DataFrame en une liste de dictionnaires
        hourly_data_to_insert = df_hourly.to_dict(orient='records')
        
        # Insérer les données horaires en bloc
        # La bibliothèque Supabase gère l'envoi en plusieurs lots si nécessaire
        supabase.table('donnees_horaires').insert(hourly_data_to_insert).execute()
        
        return jsonify({'success': True, 'message': f'Simulation summary (ID: {simulation_id}) and {len(hourly_data_to_insert)} hourly records saved successfully!'}), 200

    except Exception as e:
        print(f"An error occurred in /save_to_supabase: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@app.route('/languages/<lang_code>.json')
def get_language(lang_code):
    return send_from_directory(app.config['LANGUAGES_FOLDER'], f"{lang_code}.json")

@app.route('/download_csv')
def download_csv():
    global last_simulation_df
    if last_simulation_df is None: return "No simulation data available.", 404
    df_to_save = last_simulation_df[[
        'ghi', 'avg_ghi_agrivoltaic', 
        'temp_air', 'temp_agrivoltaic', 
        'wind_speed', 'relative_humidity',
        'panel_tilt'
    ]].copy()
    df_to_save.rename(columns={
        'ghi': 'GHI_Open_Field (W/m2)',
        'avg_ghi_agrivoltaic': 'GHI_Agrivoltaic (W/m2)',
        'temp_air': 'Temperature_Open_Field (C)',
        'temp_agrivoltaic': 'Temperature_Agrivoltaic (C)',
        'wind_speed': 'Wind_Speed (m/s)',
        'relative_humidity': 'Relative_Humidity (%)',
        'panel_tilt': 'Panel_Tilt (degrees)'
    }, inplace=True)
    csv_data = df_to_save.to_csv(index=True)
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-disposition": "attachment; filename=full_simulation_data.csv"}
    )

if __name__ == '__main__':
    app.run(debug=True)

