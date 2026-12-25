import React, { useState, useEffect } from 'react';
import { api } from '../services/api';

interface ProfileFormState {
  height: string;
  weight: string;
  age: string;
  primaryGoal: string;
  specificGoals: string;
  targetRaceDate: string;
  targetDistance: string;
  fitnessLevel: string;
  activityLevel: string;
  workoutPreference: string;
  workoutDays: number;
  workoutDuration: string;
  availableEquipment: string[];
  previousInjuries: string;
  currentInjuries: string;
  dietaryPreferences: string;
  allergies: string;
  foodRestrictions: string;
  mealsPerDay: number;
  cookingSkill: string;
  budget: string;
  sleepHours: number;
  sleepQuality: string;
  stressLevel: number;
  waterIntake: number;
  smokingStatus: string;
  alcoholConsumption: string;
  medicationsSupplements: string;
  chronicConditions: string;
  reportDate: string;
  inbodyFile: File | null;
  medicalReports: File | null;
}

interface ProfileFormProps {
  onSave: () => void;
  userId: number;
}

const STEP_LABELS = ['Basics', 'Goals', 'Fitness', 'Nutrition', 'Lifestyle', 'Documents'];

const EQUIPMENT_OPTIONS = [
  'Dumbbells', 'Barbells', 'Resistance Bands', 'Kettlebells', 'Pull-up Bar',
  'Yoga Mat', 'Treadmill', 'Stationary Bike', 'Rowing Machine', 'Running Shoes Only', 'None',
];

const ProfileForm: React.FC<ProfileFormProps> = ({ onSave, userId }) => {
  const [currentStep, setCurrentStep] = useState(1);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [warnings, setWarnings] = useState<string[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isFetchingExisting, setIsFetchingExisting] = useState(true);
  const [hasExistingProfile, setHasExistingProfile] = useState(false);

  const [formData, setFormData] = useState<ProfileFormState>({
    height: '',
    weight: '',
    age: '',
    primaryGoal: '',
    specificGoals: '',
    targetRaceDate: '',
    targetDistance: '',
    fitnessLevel: 'beginner',
    activityLevel: 'moderately_active',
    workoutPreference: 'mixed',
    workoutDays: 4,
    workoutDuration: '45-60',
    availableEquipment: [],
    previousInjuries: '',
    currentInjuries: '',
    dietaryPreferences: 'balanced',
    allergies: '',
    foodRestrictions: '',
    mealsPerDay: 3,
    cookingSkill: 'intermediate',
    budget: 'moderate',
    sleepHours: 7,
    sleepQuality: 'good',
    stressLevel: 5,
    waterIntake: 2.5,
    smokingStatus: 'never',
    alcoholConsumption: 'never',
    medicationsSupplements: '',
    chronicConditions: '',
    reportDate: new Date().toISOString().slice(0, 10),
    inbodyFile: null,
    medicalReports: null,
  });

  useEffect(() => {
    let active = true;
    const loadExisting = async () => {
      try {
        const res = await api.get(`/profile/${userId}`);
        if (!active) return;
        if (res.data?.has_profile && res.data?.profile) {
          setHasExistingProfile(true);
          setFormData((prev) => ({
            ...prev,
            ...res.data.profile,
            availableEquipment: Array.isArray(res.data.profile.availableEquipment)
              ? res.data.profile.availableEquipment
              : [],
            inbodyFile: null,
            medicalReports: null,
          }));
        } else if (res.data?.profile?.age) {
          setFormData((prev) => ({ ...prev, age: String(res.data.profile.age) }));
        }
      } catch {
        // Non-fatal if user is brand new
      } finally {
        if (active) setIsFetchingExisting(false);
      }
    };
    loadExisting();
    return () => {
      active = false;
    };
  }, [userId]);

  const calculateBMI = () => {
    const h = parseFloat(formData.height) / 100;
    const w = parseFloat(formData.weight);
    if (h > 0.5 && w > 0) return (w / (h * h)).toFixed(1);
    return '';
  };

  const getBMICategory = (bmi: number) => {
    if (bmi < 18.5) return { label: 'Underweight', badge: 'vs-badge-blue' };
    if (bmi < 25) return { label: 'Normal weight', badge: 'vs-badge-green' };
    if (bmi < 30) return { label: 'Overweight', badge: 'vs-badge-amber' };
    return { label: 'Obese', badge: 'vs-badge-red' };
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => {
    const { name, value, type } = e.target;
    if (type === 'checkbox') {
      const checked = (e.target as HTMLInputElement).checked;
      setFormData((prev) => {
        const list = new Set(prev.availableEquipment);
        if (checked) list.add(value);
        else list.delete(value);
        return { ...prev, availableEquipment: Array.from(list) };
      });
    } else if (type === 'number' || type === 'range') {
      setFormData((prev) => ({
        ...prev,
        [name]: name === 'height' || name === 'weight' || name === 'age' ? value : Number(value),
      }));
    } else {
      setFormData((prev) => ({ ...prev, [name]: value }));
    }
    if (error) setError('');
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, files } = e.target;
    if (files && files[0]) {
      setFormData((prev) => ({ ...prev, [name]: files[0] }));
    }
  };

  const validateStep = (step: number): string | null => {
    if (step === 1) {
      const h = parseFloat(formData.height);
      const w = parseFloat(formData.weight);
      const a = parseInt(formData.age, 10);
      if (!h || h < 100 || h > 250) return 'Please enter a valid height (100–250 cm).';
      if (!w || w < 30 || w > 300) return 'Please enter a valid weight (30–300 kg).';
      if (!a || a < 13 || a > 110) return 'Please enter a valid age (13–110 years).';
    }
    if (step === 2) {
      if (!formData.primaryGoal) return 'Please select your primary goal.';
      if (!formData.specificGoals.trim()) return 'Please briefly describe your specific goals.';
    }
    if (step === 5) {
      if (formData.sleepHours < 2 || formData.sleepHours > 14) return 'Sleep hours should be between 2 and 14.';
      if (formData.waterIntake < 0.5 || formData.waterIntake > 10) return 'Water intake should be between 0.5 and 10 liters.';
    }
    return null;
  };

  const nextStep = () => {
    const err = validateStep(currentStep);
    if (err) {
      setError(err);
      return;
    }
    setError('');
    setCurrentStep((s) => Math.min(s + 1, 6));
  };

  const prevStep = () => {
    setError('');
    setCurrentStep((s) => Math.max(s - 1, 1));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    for (let s = 1; s <= 5; s++) {
      const err = validateStep(s);
      if (err) {
        setCurrentStep(s);
        setError(err);
        return;
      }
    }

    setIsLoading(true);
    setError('');
    setSuccess('');
    setWarnings([]);

    const fd = new FormData();
    Object.entries(formData).forEach(([key, value]) => {
      if (key === 'availableEquipment') {
        fd.append(key, JSON.stringify(value));
      } else if (key === 'inbodyFile' || key === 'medicalReports') {
        if (value) fd.append(key, value as File);
      } else {
        fd.append(key, String(value ?? ''));
      }
    });
    fd.append('user_id', String(userId));
    fd.append('bmi', calculateBMI());

    try {
      const res = await api.post('/profile', fd);
      const docsCount = res.data.ingested_documents?.length || 0;
      setSuccess(
        `Profile saved & indexed (${res.data.profile_chunks_indexed || 4} profile chunks` +
          (docsCount ? `, ${docsCount} report(s) extracted` : '') +
          '). Redirecting to Coach Plans...'
      );
      if (Array.isArray(res.data.warnings) && res.data.warnings.length > 0) {
        setWarnings(res.data.warnings);
      }
      setTimeout(() => onSave(), warnings.length > 0 ? 1800 : 900);
    } catch (err: any) {
      setError(err.response?.data?.error || 'Could not save profile. Please try again.');
    } finally {
      setIsLoading(false);
    }
  };

  if (isFetchingExisting) {
    return (
      <div className="vs-container-narrow" style={{ textAlign: 'center', paddingTop: 80 }}>
        <div className="vs-spinner vs-spinner-lg" />
        <p style={{ color: 'var(--vs-text-secondary)', marginTop: 14 }}>Loading your profile...</p>
      </div>
    );
  }

  const bmiStr = calculateBMI();
  const bmiCat = bmiStr ? getBMICategory(parseFloat(bmiStr)) : null;

  return (
    <div className="vs-container-narrow">
      <div className="vs-page-header" style={{ marginBottom: 18 }}>
        <div>
          <h1 className="vs-title">{hasExistingProfile ? 'Update Health Profile' : 'Build Your Health Profile'}</h1>
          <p className="vs-subtitle">
            Form data is combined with extracted InBody/BMI scans and lab PDFs inside your Hybrid RAG Knowledge Base.
          </p>
        </div>
        {hasExistingProfile && <span className="vs-badge vs-badge-teal">Editing saved profile</span>}
      </div>

      <div className="vs-card">
        <div className="vs-stepper">
          {STEP_LABELS.map((label, idx) => {
            const stepNum = idx + 1;
            const cls = stepNum < currentStep ? 'done' : stepNum === currentStep ? 'active' : '';
            return (
              <button
                key={label}
                type="button"
                onClick={() => setCurrentStep(stepNum)}
                className={`vs-step ${cls}`}
                style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 0, fontFamily: 'inherit' }}
              >
                <div className="vs-step-bar" />
                <span>{stepNum}. {label}</span>
              </button>
            );
          })}
        </div>

        {error && <div className="vs-alert vs-alert-error">{error}</div>}
        {success && <div className="vs-alert vs-alert-success">{success}</div>}
        {warnings.map((w, idx) => (
          <div key={idx} className="vs-alert vs-alert-warning">{w}</div>
        ))}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          {currentStep === 1 && (
            <>
              <h3 className="vs-section-title">Personal Measurements</h3>
              <div className="vs-grid-3">
                <div className="vs-field">
                  <label className="vs-label">Height (cm) *</label>
                  <input type="number" name="height" value={formData.height} onChange={handleChange} className="vs-input" placeholder="175" min={100} max={250} required />
                </div>
                <div className="vs-field">
                  <label className="vs-label">Weight (kg) *</label>
                  <input type="number" name="weight" value={formData.weight} onChange={handleChange} className="vs-input" placeholder="72" min={30} max={300} step="0.1" required />
                </div>
                <div className="vs-field">
                  <label className="vs-label">Age *</label>
                  <input type="number" name="age" value={formData.age} onChange={handleChange} className="vs-input" placeholder="26" min={13} max={110} required />
                </div>
              </div>
              {bmiStr && bmiCat && (
                <div className="vs-card-soft" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10 }}>
                  <div>
                    <div className="vs-kpi-label">Calculated Form BMI</div>
                    <div style={{ fontSize: '1.35rem', fontWeight: 800, marginTop: 2 }}>{bmiStr} kg/m²</div>
                  </div>
                  <span className={`vs-badge ${bmiCat.badge}`}>{bmiCat.label}</span>
                </div>
              )}
            </>
          )}

          {currentStep === 2 && (
            <>
              <h3 className="vs-section-title">Goals &amp; Race Targets</h3>
              <div className="vs-field">
                <label className="vs-label">Primary Goal *</label>
                <select name="primaryGoal" value={formData.primaryGoal} onChange={handleChange} className="vs-select" required>
                  <option value="">Select your primary goal</option>
                  <option value="marathon_prep">Marathon / Endurance Preparation</option>
                  <option value="weight_loss">Weight Loss &amp; Body Recomposition</option>
                  <option value="muscle_building">Muscle Building</option>
                  <option value="weight_gain">Healthy Weight Gain</option>
                  <option value="maintain_weight">Maintain Current Weight</option>
                  <option value="improve_fitness">Improve Overall Fitness</option>
                  <option value="improve_health">Improve Health &amp; Biomarkers</option>
                </select>
              </div>
              <div className="vs-grid-2">
                <div className="vs-field">
                  <label className="vs-label">Target Event / Distance (optional)</label>
                  <input type="text" name="targetDistance" value={formData.targetDistance} onChange={handleChange} className="vs-input" placeholder="e.g. Full Marathon (42.2 km) / Half / 10K" />
                </div>
                <div className="vs-field">
                  <label className="vs-label">Target Date (optional)</label>
                  <input type="date" name="targetRaceDate" value={formData.targetRaceDate} onChange={handleChange} className="vs-input" />
                </div>
              </div>
              <div className="vs-field">
                <label className="vs-label">Specific Goals &amp; Motivation *</label>
                <textarea name="specificGoals" value={formData.specificGoals} onChange={handleChange} className="vs-textarea" rows={4} placeholder="Describe target pace, fat loss or muscle goals, timeline, and motivation..." required />
              </div>
            </>
          )}

          {currentStep === 3 && (
            <>
              <h3 className="vs-section-title">Training &amp; Injury Safety</h3>
              <div className="vs-grid-2">
                <div className="vs-field">
                  <label className="vs-label">Fitness Level</label>
                  <select name="fitnessLevel" value={formData.fitnessLevel} onChange={handleChange} className="vs-select">
                    <option value="no_experience">No Experience</option>
                    <option value="beginner">Beginner</option>
                    <option value="intermediate">Intermediate</option>
                    <option value="advanced">Advanced</option>
                  </select>
                </div>
                <div className="vs-field">
                  <label className="vs-label">Daily Activity Level</label>
                  <select name="activityLevel" value={formData.activityLevel} onChange={handleChange} className="vs-select">
                    <option value="sedentary">Sedentary</option>
                    <option value="lightly_active">Lightly Active</option>
                    <option value="moderately_active">Moderately Active</option>
                    <option value="very_active">Very Active</option>
                    <option value="extremely_active">Extremely Active</option>
                  </select>
                </div>
                <div className="vs-field">
                  <label className="vs-label">Workout Preference</label>
                  <select name="workoutPreference" value={formData.workoutPreference} onChange={handleChange} className="vs-select">
                    <option value="home">Home Workout</option>
                    <option value="gym">Gym Workout</option>
                    <option value="outdoor">Outdoor Running / Activities</option>
                    <option value="mixed">Mixed (Running + Strength)</option>
                  </select>
                </div>
                <div className="vs-grid-2" style={{ gap: 10 }}>
                  <div className="vs-field">
                    <label className="vs-label">Days / Week</label>
                    <input type="number" name="workoutDays" min={1} max={7} value={formData.workoutDays} onChange={handleChange} className="vs-input" />
                  </div>
                  <div className="vs-field">
                    <label className="vs-label">Duration (min)</label>
                    <select name="workoutDuration" value={formData.workoutDuration} onChange={handleChange} className="vs-select">
                      <option value="15-30">15–30</option>
                      <option value="30-45">30–45</option>
                      <option value="45-60">45–60</option>
                      <option value="60+">60+</option>
                    </select>
                  </div>
                </div>
              </div>
              <div className="vs-field">
                <label className="vs-label">Available Equipment</label>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))', gap: 8, marginTop: 4 }}>
                  {EQUIPMENT_OPTIONS.map((eq) => (
                    <label key={eq} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '0.85rem', padding: '6px 10px', border: '1px solid var(--vs-border)', borderRadius: 8, background: formData.availableEquipment.includes(eq) ? 'var(--vs-primary-soft)' : 'var(--vs-surface-soft)', cursor: 'pointer' }}>
                      <input type="checkbox" value={eq} checked={formData.availableEquipment.includes(eq)} onChange={handleChange} />
                      <span>{eq}</span>
                    </label>
                  ))}
                </div>
              </div>
              <div className="vs-grid-2">
                <div className="vs-field">
                  <label className="vs-label">Previous Injuries</label>
                  <textarea name="previousInjuries" value={formData.previousInjuries} onChange={handleChange} className="vs-textarea" rows={2} placeholder="e.g. Right ankle sprain (2024)..." />
                </div>
                <div className="vs-field">
                  <label className="vs-label">Current Injuries or Pain</label>
                  <textarea name="currentInjuries" value={formData.currentInjuries} onChange={handleChange} className="vs-textarea" rows={2} placeholder="e.g. Mild left knee pain on long runs..." />
                </div>
              </div>
            </>
          )}

          {currentStep === 4 && (
            <>
              <h3 className="vs-section-title">Nutrition &amp; Allergies</h3>
              <div className="vs-grid-2">
                <div className="vs-field">
                  <label className="vs-label">Dietary Preference</label>
                  <select name="dietaryPreferences" value={formData.dietaryPreferences} onChange={handleChange} className="vs-select">
                    <option value="balanced">Balanced</option>
                    <option value="high_protein">High Protein</option>
                    <option value="mediterranean">Mediterranean</option>
                    <option value="vegetarian">Vegetarian</option>
                    <option value="vegan">Vegan</option>
                    <option value="low_carb">Low Carb</option>
                    <option value="keto">Keto</option>
                    <option value="paleo">Paleo</option>
                  </select>
                </div>
                <div className="vs-field">
                  <label className="vs-label">Meals Per Day</label>
                  <select name="mealsPerDay" value={formData.mealsPerDay} onChange={handleChange} className="vs-select">
                    {[2, 3, 4, 5, 6].map((n) => (
                      <option key={n} value={n}>{n} meals / day</option>
                    ))}
                  </select>
                </div>
                <div className="vs-field">
                  <label className="vs-label">Cooking Skill</label>
                  <select name="cookingSkill" value={formData.cookingSkill} onChange={handleChange} className="vs-select">
                    <option value="beginner">Beginner</option>
                    <option value="intermediate">Intermediate</option>
                    <option value="advanced">Advanced</option>
                  </select>
                </div>
                <div className="vs-field">
                  <label className="vs-label">Food Budget</label>
                  <select name="budget" value={formData.budget} onChange={handleChange} className="vs-select">
                    <option value="low">Low</option>
                    <option value="moderate">Moderate</option>
                    <option value="high">High</option>
                  </select>
                </div>
              </div>
              <div className="vs-field">
                <label className="vs-label">Food Allergies (strictly excluded by agents)</label>
                <textarea name="allergies" value={formData.allergies} onChange={handleChange} className="vs-textarea" rows={2} placeholder="e.g. Peanuts, shellfish, lactose..." />
              </div>
              <div className="vs-field">
                <label className="vs-label">Food Restrictions or Dislikes</label>
                <textarea name="foodRestrictions" value={formData.foodRestrictions} onChange={handleChange} className="vs-textarea" rows={2} placeholder="e.g. No pork, dislike mushrooms..." />
              </div>
            </>
          )}

          {currentStep === 5 && (
            <>
              <h3 className="vs-section-title">Sleep, Recovery &amp; Medical Context</h3>
              <div className="vs-grid-2">
                <div className="vs-field">
                  <label className="vs-label">Sleep Hours / Night</label>
                  <input type="number" name="sleepHours" min={2} max={14} step="0.5" value={formData.sleepHours} onChange={handleChange} className="vs-input" />
                </div>
                <div className="vs-field">
                  <label className="vs-label">Sleep Quality</label>
                  <select name="sleepQuality" value={formData.sleepQuality} onChange={handleChange} className="vs-select">
                    <option value="poor">Poor</option>
                    <option value="fair">Fair</option>
                    <option value="good">Good</option>
                    <option value="excellent">Excellent</option>
                  </select>
                </div>
                <div className="vs-field">
                  <label className="vs-label">Stress Level ({formData.stressLevel}/10)</label>
                  <input type="range" name="stressLevel" min={1} max={10} value={formData.stressLevel} onChange={handleChange} />
                </div>
                <div className="vs-field">
                  <label className="vs-label">Daily Water Intake (Liters)</label>
                  <input type="number" name="waterIntake" min={0.5} max={10} step="0.25" value={formData.waterIntake} onChange={handleChange} className="vs-input" />
                </div>
                <div className="vs-field">
                  <label className="vs-label">Smoking Status</label>
                  <select name="smokingStatus" value={formData.smokingStatus} onChange={handleChange} className="vs-select">
                    <option value="never">Never</option>
                    <option value="former">Former</option>
                    <option value="occasional">Occasional</option>
                    <option value="regular">Regular</option>
                  </select>
                </div>
                <div className="vs-field">
                  <label className="vs-label">Alcohol Consumption</label>
                  <select name="alcoholConsumption" value={formData.alcoholConsumption} onChange={handleChange} className="vs-select">
                    <option value="never">Never</option>
                    <option value="occasional">Occasional</option>
                    <option value="moderate">Moderate</option>
                    <option value="regular">Regular</option>
                  </select>
                </div>
              </div>
              <div className="vs-field">
                <label className="vs-label">Medications &amp; Supplements</label>
                <textarea name="medicationsSupplements" value={formData.medicationsSupplements} onChange={handleChange} className="vs-textarea" rows={2} placeholder="e.g. Vitamin D3 2000 IU, Magnesium, Iron..." />
              </div>
              <div className="vs-field">
                <label className="vs-label">Chronic Conditions or Health Notes</label>
                <textarea name="chronicConditions" value={formData.chronicConditions} onChange={handleChange} className="vs-textarea" rows={2} placeholder="e.g. Mild anemia, asthma, hypothyroidism..." />
              </div>
            </>
          )}

          {currentStep === 6 && (
            <>
              <h3 className="vs-section-title">Attach Reports &amp; Review</h3>
              <p style={{ margin: 0, fontSize: '0.88rem', color: 'var(--vs-text-secondary)' }}>
                Upload PDF or image reports now (optional — you can also add weekly scans anytime inside the{' '}
                <strong>Knowledge Base</strong> page). Attached files are automatically parsed, stored in your
                longitudinal history, and indexed into Hybrid RAG.
              </p>

              <div className="vs-field" style={{ maxWidth: 240 }}>
                <label className="vs-label">Report Date</label>
                <input type="date" name="reportDate" value={formData.reportDate} onChange={handleChange} className="vs-input" />
              </div>

              <div className="vs-grid-2">
                <label className="vs-dropzone">
                  <div style={{ fontSize: '1.6rem', marginBottom: 6 }}>📊</div>
                  <div style={{ fontWeight: 700, fontSize: '0.9rem' }}>InBody / BMI Report</div>
                  <div style={{ fontSize: '0.78rem', color: 'var(--vs-text-muted)', marginTop: 4 }}>
                    {formData.inbodyFile ? `Selected: ${formData.inbodyFile.name}` : 'PDF, PNG, JPG, WEBP, HEIC (optional)'}
                  </div>
                  <input type="file" name="inbodyFile" accept="application/pdf,image/*,.heic,.heif" onChange={handleFileChange} style={{ display: 'none' }} />
                </label>

                <label className="vs-dropzone">
                  <div style={{ fontSize: '1.6rem', marginBottom: 6 }}>🩺</div>
                  <div style={{ fontWeight: 700, fontSize: '0.9rem' }}>Medical / Blood Lab Report</div>
                  <div style={{ fontSize: '0.78rem', color: 'var(--vs-text-muted)', marginTop: 4 }}>
                    {formData.medicalReports ? `Selected: ${formData.medicalReports.name}` : 'PDF, PNG, JPG, WEBP, HEIC (optional)'}
                  </div>
                  <input type="file" name="medicalReports" accept="application/pdf,image/*,.heic,.heif" onChange={handleFileChange} style={{ display: 'none' }} />
                </label>
              </div>

              <div className="vs-card-soft">
                <div style={{ fontWeight: 700, marginBottom: 8 }}>Quick Profile Review</div>
                <div className="vs-grid-3" style={{ fontSize: '0.84rem', gap: 10 }}>
                  <div><strong>BMI:</strong> {bmiStr || '—'} {bmiCat ? `(${bmiCat.label})` : ''}</div>
                  <div><strong>Goal:</strong> {formData.primaryGoal.replace(/_/g, ' ') || '—'}</div>
                  <div><strong>Fitness:</strong> {formData.fitnessLevel.replace(/_/g, ' ')}</div>
                  <div><strong>Diet:</strong> {formData.dietaryPreferences.replace(/_/g, ' ')}</div>
                  <div><strong>Sleep:</strong> {formData.sleepHours}h ({formData.sleepQuality})</div>
                  <div><strong>Workouts:</strong> {formData.workoutDays}x / week</div>
                </div>
              </div>
            </>
          )}

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', paddingTop: 14, borderTop: '1px solid var(--vs-border)' }}>
            <button type="button" onClick={prevStep} disabled={currentStep === 1 || isLoading} className="vs-btn vs-btn-secondary">
              Previous
            </button>
            {currentStep < 6 ? (
              <button type="button" onClick={nextStep} disabled={isLoading} className="vs-btn vs-btn-primary">
                Next step →
              </button>
            ) : (
              <button type="submit" disabled={isLoading} className="vs-btn vs-btn-accent vs-btn-lg">
                {isLoading ? (
                  <><span className="vs-spinner vs-spinner-white" /> Saving &amp; indexing KB...</>
                ) : hasExistingProfile ? (
                  'Save & Re-index Profile'
                ) : (
                  'Save Profile & Open Dashboard'
                )}
              </button>
            )}
          </div>
        </form>
      </div>
    </div>
  );
};

export default ProfileForm;
