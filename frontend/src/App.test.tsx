import React from 'react';
import { render, screen } from '@testing-library/react';
import App from './App';

test('renders VitalStride AI sign-in screen when unauthenticated', async () => {
  localStorage.clear();
  render(<App />);
  const heading = await screen.findByText(/VitalStride AI/i);
  expect(heading).toBeInTheDocument();
});
