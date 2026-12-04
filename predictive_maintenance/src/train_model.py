import pandas as pd
import joblib
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report

def main():
    print("Loading tabular data...")
    # Update this path to exactly where your new data file is stored
    file_path = '../data/train.csv'  
    
    try:
        # If your file is tab-separated instead of comma-separated, 
        # change this to: pd.read_csv(file_path, sep='\t')
        df = pd.read_csv(file_path)
        
        # Strip any accidental whitespace from the column headers
        df.columns = df.columns.str.strip()
        
        # Print detected columns to help debug if it fails again
        print(f"Detected columns: {df.columns.tolist()}")

        # X represents your new feature columns
        X = df[['vibration', 'current', 'temperature']]
        
        # y represents the machine state (e.g., Healthy)
        y = df['Label'] 
        
    except FileNotFoundError:
        print(f"Error: Could not find {file_path}")
        return
    except KeyError as e:
        print(f"Error: Dataset is missing a required column: {e}")
        print("Please check the 'Detected columns' printout above to see what Pandas is reading.")
        return

    print("Splitting data into Training and Testing sets...")
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

    print("Training the Random Forest model...")
    rf_model = RandomForestClassifier(n_estimators=100, random_state=42)
    rf_model.fit(X_train, y_train)

    print("Testing the model...")
    predictions = rf_model.predict(X_test)
    accuracy = accuracy_score(y_test, predictions)
    
    print("\n==================================")
    print(f"MODEL ACCURACY: {accuracy * 100:.2f}%")
    print("==================================\n")
    print(classification_report(y_test, predictions))

    print("Saving model to machine_health_model.pkl...")
    joblib.dump(rf_model, 'machine_health_model.pkl')
    print("Model saved successfully!")

if __name__ == "__main__":
    main()